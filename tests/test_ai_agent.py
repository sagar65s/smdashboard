"""OneInfer adapter tests. All paid inference and media calls are mocked."""
import asyncio
import json
import io
import subprocess
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch, AsyncMock

import httpx
from PIL import Image

import ai_agent as a


COPY = json.dumps({"title":"Sunrise","caption":"Start your morning fresh.","hashtags":["coffee","#Morning"],"cta":"Try it today","visual_prompt":"A cup of coffee beside a sunlit window."})
OPTS = {"prompt":"Create a coffee campaign","kind":"image","ratio":"1:1","tone":"Friendly","duration":5,"audio":False,"nonce":"a"*32,"confirmed":True}
def mp4():
    return b"\x00\x00\x00\x10ftypisom\x00\x00\x00\x00\x00\x00\x00\x08moov\x00\x00\x00\x08mdat"


class Validation(unittest.TestCase):
    def test_settings(self):
        self.assertEqual(a.validate_options(OPTS)["prompt"],OPTS["prompt"])
        for diff in ({"confirmed":False},{"duration":"5"},{"kind":"audio"},{"prompt":"x"*1801},{"audio":1},{"ratio":"bad"}):
            with self.subTest(diff=diff),self.assertRaises(a.AgentError):
                a.validate_options(OPTS|diff)

    def test_conversation_id_validation(self):
        self.assertEqual(a.validate_options(OPTS)["conversation_id"],a.LEGACY_CHAT)
        self.assertEqual(a.validate_options(OPTS|{"conversation_id":"f"*32})["conversation_id"],"f"*32)
        for invalid in ("../chat",None,"a"*33,123):
            with self.assertRaises(a.AgentError):
                a.validate_options(OPTS|{"conversation_id":invalid})

    def test_language_is_inferred_from_brief(self):
        options=a.validate_options(OPTS|{"prompt":"தமிழில் ஒரு விளம்பரம் எழுதுங்கள்"})
        self.assertNotIn("language",options)
        self.assertEqual(a.validate_options(OPTS|{"language":"legacy"}) ,a.validate_options(OPTS))

    def test_auto_reply(self):
        self.assertEqual(a.validate_options(OPTS|{"kind":"auto","prompt":"Hi"})["kind"],"auto")
        kind,reply,copy,ratio,duration,audio=a.parse_agent_reply(json.dumps({"kind":"chat","reply":"Hello!"}))
        self.assertEqual((kind,reply,copy),("chat","Hello!",None))
        data=json.loads(COPY)|{"kind":"video","reply":"Here is a draft","ratio":"1:1","duration":99}
        with patch.dict(os.environ,{},clear=True):
            self.assertEqual(a.parse_agent_reply(json.dumps(data))[3:5],("9:16",4))
        with self.assertRaises(a.AgentError):a.parse_agent_reply('{"kind":"publish","reply":"Done"}')

    def test_parse_copy(self):
        brief=a.parse_copy("```json\n"+COPY+"\n```")
        self.assertEqual(brief["hashtags"],"#coffee #Morning")
        self.assertEqual(brief["title"],"Sunrise")
        for broken in ("not JSON","[]",'{"title":"only"}'):
            with self.assertRaises(a.AgentError):
                a.parse_copy(broken)

    def test_errors(self):
        for code,expected in [(403,"denied"),(402,"credits"),(429,"rate limit"),(422,"rejected"),(500,"failed")]:
            with self.subTest(code=code),self.assertRaisesRegex(a.AgentError,expected):
                a.check_response(httpx.Response(code,json={"secret":"never expose"}),"generation")
        with self.assertRaises(a.AgentError):
            a.check_response(httpx.Response(200,json={"api_details":{"api_status":"failed"}}),"generation")

    def test_available_and_limits(self):
        with patch.dict(os.environ,{"ONEINFER_API_KEY":"test","ONEINFER_ALLOWED_EMAILS":"a@example.org","ONEINFER_DAILY_LIMIT":"2","ONEINFER_USER_DAILY_LIMIT":"1"},clear=True):
            self.assertTrue(a.available("A@example.org"))
            self.assertFalse(a.available("b@example.org"))
            os.environ["ONEINFER_DAILY_LIMIT"]="0"
            self.assertFalse(a.available("a@example.org"))
        with patch.dict(os.environ,{},clear=True):
            self.assertFalse(a.available("a@example.org"))

    def test_default_model_routing(self):
        with patch.dict(os.environ,{"ONEINFER_TEXT_PROVIDER":"openai","ONEINFER_IMAGE_PROVIDER":"openai"},clear=True):
            self.assertEqual(a.model_payload("text"),{"model":"google/gemini-3.1-flash-lite"})
            self.assertEqual(a.model_labels()["image"],"Nano Banana 2")
            self.assertEqual(a.image_payload("Product", "9:16")["size"],"auto")
            self.assertIn("9:16 aspect ratio",a.image_payload("Product","9:16")["messages"][0]["content"])
            video=a.video_payload("Product",OPTS|{"ratio":"9:16","duration":8,"audio":True})
            self.assertEqual(video,{"model":"google/veo-3.1-lite","prompt":"Product","resolution":"720p","aspect_ratio":"9:16","duration":8,"generate_audio":True,"camera_fixed":False,"service_tier":"default"})

    def test_veo_video_constraints(self):
        with patch.dict(os.environ,{},clear=True):
            self.assertEqual(a.video_options(),{"ratios":["9:16","16:9"],"durations":[4,6,8],"resolution":"720p"})
            for duration in (4,6,8):
                for ratio in ("9:16","16:9"):
                    self.assertEqual(a.validate_options(OPTS|{"kind":"video","duration":duration,"ratio":ratio})["duration"],duration)
            for diff in ({"duration":5},{"duration":10},{"ratio":"1:1"}):
                with self.assertRaisesRegex(a.AgentError,"supported video"):
                    a.validate_options(OPTS|{"kind":"video","duration":8,"ratio":"9:16"}|diff)

    def test_seedance_override(self):
        with patch.dict(os.environ,{"ONEINFER_VIDEO_MODEL":"bytedance/Seedance-2.5-flash"},clear=True):
            options=a.validate_options(OPTS|{"kind":"video","duration":10})
            self.assertEqual(a.video_options()["durations"],[5,8,10])
            payload=a.video_payload("A product",options)
            self.assertEqual(payload["model"],"bytedance/Seedance-2.5-flash")
            self.assertNotIn("camera_fixed",payload)

    def test_legacy_override(self):
        with patch.dict(os.environ,{"ONEINFER_IMAGE_MODEL":"dall-e-3","ONEINFER_IMAGE_PROVIDER":"openai"},clear=True):
            p=a.image_payload("Product","16:9")
            self.assertEqual(p["size"],"1792x1024")
            self.assertEqual(p["provider"],"openai")
            self.assertEqual(p["model"],"dall-e-3")

    def test_uploaded_photo_real_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            source=io.BytesIO()
            Image.new("RGB",(900,600),"blue").save(source,format="PNG")
            final,kind,frames=a.prepare_attachment(source.getvalue(),"photo.png",tmp)
            self.assertEqual(kind,"image")
            self.assertEqual(final.suffix,".jpg")
            self.assertEqual(len(frames),1)
            self.assertTrue(a.attachment_content("describe",{"reference_frames":frames})[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
            with self.assertRaises(a.AgentError):a.prepare_attachment(b"not a photo","fake.jpg",tmp)
            with self.assertRaises(a.AgentError):a.prepare_attachment(b"x","file.exe",tmp)
            with patch.object(a,"MAX_UPLOAD_IMAGE",1):
                with self.assertRaises(a.AgentError):a.prepare_attachment(b"aa","large.jpg",tmp)

    def test_video_attachment_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/"input.mp4"
            subprocess.run([a.imageio_ffmpeg.get_ffmpeg_exe(),"-hide_banner","-loglevel","error","-f","lavfi","-i","color=red:s=320x240:d=1","-c:v","libx264","-pix_fmt","yuv420p","-y",str(src)],check=True,timeout=30)
            final,kind,frames=a.prepare_attachment(src.read_bytes(),"video.mp4",tmp)
            self.assertEqual(kind,"video")
            self.assertEqual(final.read_bytes(),src.read_bytes())
            self.assertGreaterEqual(len(frames),1)
            self.assertLessEqual(len(frames),4)
            with self.assertRaises(a.AgentError):a.prepare_attachment(mp4(),"corrupt.mp4",tmp)

    def test_media_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"in.download"
            Image.new("RGB",(30,20),"blue").save(path,format="PNG")
            final=a.normalize(path,"image")
            self.assertEqual(final.suffix,".jpg")
            with Image.open(final) as im:
                self.assertEqual(im.format,"JPEG")
            path.write_bytes(mp4())
            self.assertEqual(a.normalize(path,"video").suffix,".mp4")
            path.write_bytes(mp4()[:-1])
            with self.assertRaises(a.AgentError):a.normalize(path,"video")


class Adapter(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.env=patch.dict(os.environ,{"ONEINFER_API_KEY":"fake-test-key"},clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.requests=[]
        self.job={"dir":self.tmp}
        self.fail_media=False

    def response(self,req):
        self.requests.append(req)
        path=req.url.path
        if path.endswith("oauth-authentication"):
            self.assertEqual(req.url.params["api_key"],"fake-test-key")
            return httpx.Response(200,json={"access_token":"fake-token"})
        self.assertEqual(req.headers.get("authorization"),"Bearer fake-token")
        body=json.loads(req.content)
        self.assertNotIn("fake-test-key",req.content.decode())
        if path.endswith("/chat/completions"):
            self.assertFalse(body["stream"])
            self.assertEqual(body["model"],"google/gemini-3.1-flash-lite")
            self.assertNotIn("provider",body)
            self.assertIn(OPTS["prompt"],body["messages"][1]["content"])
            return httpx.Response(200,json={"data":{"text":COPY}})
        if self.fail_media:
            return httpx.Response(402,json={"message":"internal detail"})
        if path.endswith("generate-image"):
            self.assertEqual(body["number"],1)
            self.assertEqual(body["size"],"auto")
            self.assertEqual(body["model"],"google/gemini-3.1-flash-image")
            self.assertNotIn("provider",body)
            self.assertIn("1:1 aspect ratio",body["messages"][0]["content"])
            return httpx.Response(200,json={"data":{"images":[{"url":"https://media.example.test/test.png"}]}})
        self.assertEqual(body["model"],"google/veo-3.1-lite")
        self.assertEqual(body["resolution"],"720p")
        self.assertNotIn("size",body)
        self.assertEqual(body["duration"],8)
        self.assertEqual(body["aspect_ratio"],"9:16")
        self.assertFalse(body["camera_fixed"])
        self.assertEqual(body["service_tier"],"default")
        return httpx.Response(200,json={"data":{"videos":[{"url":"https://media.example.test/test.mp4"}]}})

    async def download(self,url,path):
        if url.endswith(".mp4"):path.write_bytes(mp4())
        else:Image.new("RGB",(20,30),"red").save(path,format="PNG")

    async def run_generation(self,kind):
        factory=httpx.AsyncClient
        with patch.object(a.httpx,"AsyncClient",side_effect=lambda **kw:factory(transport=httpx.MockTransport(self.response),**kw)),patch.object(a,"download",side_effect=self.download):
            await a.generate(self.job,OPTS|{"kind":kind}|({"duration":8,"ratio":"9:16"} if kind=="video" else {}))

    async def test_caption_reuses_uploaded_photo(self):
        image=io.BytesIO()
        Image.new("RGB",(50,50),"blue").save(image,format="PNG")
        final,kind,frames=a.prepare_attachment(image.getvalue(),"photo.png",self.tmp.name)
        self.job.update(attachment=final,attachment_kind=kind,reference_frames=frames)
        reply=json.dumps(json.loads(COPY)|{"kind":"attachment","reply":"Caption for your uploaded photo"})
        async def req(client,path,phase,**kw):
            if path=="oauth-authentication":return {"access_token":"token"}
            self.assertEqual(path,"chat/completions")
            content=kw["json"]["messages"][1]["content"]
            self.assertEqual(content[1]["type"],"image_url")
            self.assertIn("data:image/jpeg;base64,",content[1]["image_url"]["url"])
            return {"data":{"text":reply}}
        with patch.object(a,"request",side_effect=req) as request:
            await a.generate(self.job,OPTS|{"kind":"auto"})
        self.assertEqual(self.job["media"],final)
        self.assertTrue(self.job["reused_attachment"])
        self.assertEqual(request.call_count,2)

    async def test_provider_failure_keeps_original(self):
        image=io.BytesIO()
        Image.new("RGB",(50,50),"blue").save(image,format="PNG")
        final,kind,frames=a.prepare_attachment(image.getvalue(),"photo.png",self.tmp.name)
        self.job.update(attachment=final,attachment_kind=kind,reference_frames=frames)
        with patch.object(a,"generate",side_effect=a.AgentError("provider rejected media")):
            await a.execute(self.job,OPTS|{"kind":"auto"})
        self.assertEqual(self.job["status"],"failed")
        self.assertTrue(final.is_file())

    async def test_auto_chat_no_media(self):
        reply=json.dumps({"kind":"chat","reply":"What would you like to create?"})
        async def req(client,path,phase,**kw):
            if path=="oauth-authentication":return {"access_token":"token"}
            self.assertEqual(path,"chat/completions")
            self.assertIn("earlier brief",kw["json"]["messages"][1]["content"])
            return {"data":{"text":reply}}
        with patch.object(a,"request",side_effect=req) as request:
            await a.generate(self.job,OPTS|{"kind":"auto","context":[{"prompt":"earlier brief"}]})
        self.assertEqual(self.job["reply"],"What would you like to create?")
        self.assertEqual(self.job["kind"],"chat")
        self.assertIsNone(self.job["copy"])
        self.assertEqual(request.call_count,2)

    async def test_auto_video_obeys_video_quota(self):
        reply=json.dumps(json.loads(COPY)|{"kind":"video","reply":"Here is a video draft","ratio":"9:16","duration":4})
        async def req(client,path,phase,**kw):
            if path=="oauth-authentication":return {"access_token":"token"}
            self.assertEqual(path,"chat/completions")
            return {"data":{"text":reply}}
        self.job["owner"]=1
        with patch.object(a,"request",side_effect=req) as request,patch.object(a,"reserve_video",side_effect=a.AgentError("Video limit")):
            with self.assertRaisesRegex(a.AgentError,"Video limit"):await a.generate(self.job,OPTS|{"kind":"auto"})
        self.assertEqual(request.call_count,2)
        self.assertEqual(self.job["kind"],"video")

    async def test_auto_context_workspace_isolated(self):
        a.jobs.clear()
        async def fake(job,opts):
            job["reply"]="Hello";job["kind"]="chat"
        with patch.object(a,"reserve"),patch.object(a,"generate",side_effect=fake) as generate:
            await a.start(111,222,OPTS|{"kind":"auto","prompt":"First message"})
            await asyncio.gather(*list(a.tasks))
            await a.start(111,223,OPTS|{"kind":"auto","prompt":"Other workspace","nonce":"b"*32})
            await asyncio.gather(*list(a.tasks))
            await a.start(111,222,OPTS|{"kind":"auto","prompt":"Follow up","nonce":"c"*32})
            await asyncio.gather(*list(a.tasks))
            context=generate.call_args.args[1]["context"]
            self.assertEqual([j["prompt"] for j in context],["First message"])
        for job in a.jobs.values():job["dir"].cleanup()
        a.jobs.clear()

    async def test_conversation_context_and_nonce_isolation(self):
        a.jobs.clear()
        async def fake(job,opts):
            job["reply"]="Hello";job["kind"]="chat"
        async def send(chat, prompt, nonce):
            result=await a.start(111,222,OPTS|{"kind":"auto","prompt":prompt,"nonce":nonce,"conversation_id":chat})
            await asyncio.gather(*list(a.tasks))
            return result
        try:
            with patch.object(a,"reserve"),patch.object(a,"generate",side_effect=fake) as generate:
                first=await send("d"*32,"First chat","a"*32)
                second=await send("e"*32,"Separate chat","a"*32)
                self.assertNotEqual(first["id"],second["id"])
                self.assertEqual(generate.call_args.args[1]["context"],[])
                third=await send("d"*32,"Follow up","b"*32)
                self.assertEqual([j["prompt"] for j in generate.call_args.args[1]["context"]],["First chat"])
                self.assertEqual(a.snapshot(third)["conversation_id"],"d"*32)
                self.assertEqual(len(a.owned_jobs(111,222)),3)
                self.assertEqual(a.owned_jobs(222,222),[])
        finally:
            for job in a.jobs.values():
                if job.get("dir"):job["dir"].cleanup()
            a.jobs.clear()

    async def test_text_only(self):
        await self.run_generation("text")
        self.assertEqual(self.job["copy"]["title"],"Sunrise")
        self.assertNotIn("media",self.job)
        self.assertEqual(len(self.requests),2)

    async def test_image(self):
        await self.run_generation("image")
        self.assertTrue(self.job["media"].exists())
        self.assertEqual(self.job["media"].suffix,".jpg")
        self.assertEqual(len(self.requests),3)

    async def test_video(self):
        await self.run_generation("video")
        self.assertEqual(self.job["media"].suffix,".mp4")
        self.assertEqual(len(self.requests),3)

    async def test_invalid_video_never_calls_provider(self):
        with patch.object(a.httpx,"AsyncClient") as factory:
            with self.assertRaisesRegex(a.AgentError,"supported video"):
                await a.generate(self.job,OPTS|{"kind":"video","duration":10})
            factory.assert_not_called()

    async def test_partial_on_failure(self):
        self.fail_media=True
        factory=httpx.AsyncClient
        with patch.object(a.httpx,"AsyncClient",side_effect=lambda **kw:factory(transport=httpx.MockTransport(self.response),**kw)):
            await a.execute(self.job,OPTS)
        self.assertEqual(self.job["status"],"partial")
        self.assertIsNone(self.job["media"])
        self.assertIn("credits",self.job["error"])
        self.assertEqual(len(self.requests),3)

    async def test_private_url_rejected(self):
        for url in ("http://1.1.1.1/x","https://user:pass@1.1.1.1/x","https://127.0.0.1/x","https://169.254.169.254/x","https://[::1]/x","https://10.0.0.1/x"):
            with self.subTest(url=url),self.assertRaises(a.AgentError):
                await a.public_target(url)

    async def test_pin_public_address(self):
        loop=asyncio.get_running_loop()
        with patch.object(loop,"getaddrinfo",new=AsyncMock(return_value=[(2,1,6,"",("8.8.8.8",443))])):
            url,host=await a.public_target("https://cdn.example.com/file?token=abc")
        self.assertEqual(url,"https://8.8.8.8/file?token=abc")
        self.assertEqual(host,"cdn.example.com")

    async def test_jobs_are_isolated_and_idempotent(self):
        a.jobs.clear()
        finished=asyncio.Event()
        async def fake(job,opts):
            await finished.wait()
            job["copy"]=a.parse_copy(COPY)
        with patch.object(a,"reserve") as reserve,patch.object(a,"generate",side_effect=fake):
            j=await a.start(111,222,OPTS)
            duplicate=await a.start(111,222,OPTS)
            self.assertEqual(j["id"],duplicate["id"])
            self.assertEqual(reserve.call_count,1)
            self.assertEqual(a.owned_jobs(112,222),[])
            self.assertEqual(a.owned_jobs(111,223),[])
            with self.assertRaises(a.AgentError): await a.start(111,223,OPTS|{"nonce":"b"*32})
            finished.set()
            await asyncio.gather(*list(a.tasks))
            self.assertEqual(j["status"],"ready")
            j["expires"]=time.monotonic()-1
            a.prune()
            self.assertFalse(a.jobs)

    async def test_quota_failure_starts_no_job(self):
        a.jobs.clear()
        with patch.object(a,"reserve",side_effect=a.AgentError("Quota")):
            with self.assertRaisesRegex(a.AgentError,"Quota"):
                await a.start(7,8,OPTS)
        self.assertFalse(a.jobs)


if __name__=="__main__":
    unittest.main()
