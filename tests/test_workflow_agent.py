import json
import os
import tempfile
from types import SimpleNamespace
from PIL import Image
import unittest
from unittest.mock import patch, AsyncMock
import httpx
import workflow_agent as w
import ai_agent as a

URL = "https://api.oneinfer.ai/v1/workflows/webhook/test-private-value"
RESPONSE = {
    "status":"success","generation_type":"content","topic":"CruxHub solutions",
    "platforms":["Instagram","Facebook","YouTube"],"published":False,
    "content":{"instagram":{"caption":"Instagram caption","hashtags":["#CruxHub","Innovation"]},
               "facebook":{"post_text":"Facebook post","hashtags":["CruxHub"]},
               "youtube":{"title":"YouTube title","description":"YouTube description","tags":["social media","innovation"]}}
}
OPTIONS = {"prompt":"Create professional English social content for CruxHub"}

class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ,{"ONEINFER_WORKFLOW_URL":URL,"ONEINFER_API_KEY":""},clear=True))

    def test_key_not_required_and_invalid_url_no_fallback(self):
        self.assertTrue(a.available("demo@example.com"))
        self.assertTrue(w.usable())
        self.assertIn("AgentWorks",a.model_labels()["text"])
        for invalid in ("https://oneinfer.ai.bad.example/webhook","http://oneinfer.ai/hook",
                        "https://oneinfer.ai@evil.example/hook","https://oneinfer.ai:123/hook",
                        "https://oneinfer.ai/hook#secret","https://127.0.0.1/hook"):
            with self.subTest(invalid=invalid),patch.dict(os.environ,{"ONEINFER_WORKFLOW_URL":invalid,"ONEINFER_API_KEY":"legacy"}):
                self.assertFalse(a.available("demo@example.com"))

    def test_parse_platforms(self):
        for response in (RESPONSE,{"data":{"output":RESPONSE}},{"result":RESPONSE}):
            copies,reply=w.parse_result(response)
            self.assertEqual(list(copies),["instagram","facebook","youtube"])
            self.assertEqual(copies["facebook"]["caption"],"Facebook post")
            self.assertEqual(copies["instagram"]["hashtags"],"#CruxHub #Innovation")
            self.assertEqual(copies["youtube"]["keywords"],"social media, innovation")
            self.assertIn("Review",reply)

    def test_serialized_and_node_outputs(self):
        text=json.dumps(RESPONSE)
        for response in ({"run_id":"x","status":"completed","output":text},
                         {"status":"completed","result":{"text":"```json\n"+text+"\n```"}},
                         {"run_id":"x","outputs":{"Return Text":RESPONSE}},
                         text):
            with self.subTest(response=str(response)[:60]):
                self.assertEqual(len(w.parse_result(response)[0]),3)

    def test_receipt_and_missing_output_messages_differ(self):
        for receipt in ({"run_id":"x"},{"run_id":"x","status":"running"},{"data":{"status":"QUEUED"}}):
            with self.subTest(receipt=receipt),self.assertRaisesRegex(w.WorkflowError,"accepted the run"):
                w.parse_result(receipt)
        with self.assertRaisesRegex(w.WorkflowError,"no final draft"):
            w.parse_result({"run_id":"x","status":"completed","steps":[]})

    async def test_log_has_field_names_but_no_values(self):
        reply={"status":"completed","run_id":"private-id","output":"private words"}
        with self.assertLogs("studio.workflow","WARNING") as logs,self.assertRaises(w.WorkflowError):
            await w.invoke(OPTIONS,transport=httpx.MockTransport(lambda req:httpx.Response(200,json=reply)))
        self.assertIn('"output": "str"',logs.output[0])
        self.assertNotIn("private",logs.output[0])

    async def test_callback_delivers_result_after_receipt(self):
        def handler(req):
            request_id=json.loads(req.content)["request_id"]
            self.assertTrue(w.deliver(request_id,json.dumps(RESPONSE)))
            self.assertFalse(w.deliver(request_id,RESPONSE))
            return httpx.Response(202,json={"execution_id":"x","status":"queued"})
        with patch.dict(os.environ,{"ONEINFER_CALLBACK_SECRET":"s"*32}):
            variants,_=await w.invoke(OPTIONS,transport=httpx.MockTransport(handler))
            self.assertTrue(w.callback_authorized("s"*32))
            self.assertFalse(w.callback_authorized("wrong"))
        self.assertEqual(len(variants),3)
        self.assertEqual(w.pending,{})
        self.assertFalse(w.callback_authorized(""))

    async def test_callback_that_never_arrives(self):
        reply=httpx.MockTransport(lambda req:httpx.Response(202,json={"execution_id":"x","status":"queued"}))
        with patch.dict(os.environ,{"ONEINFER_CALLBACK_SECRET":"s"*32}),patch.object(w,"CALLBACK_WAIT",0.01):
            with self.assertRaisesRegex(w.WorkflowError,"did not send its result back"):
                await w.invoke(OPTIONS,transport=reply)
        self.assertEqual(w.pending,{})

    async def test_disabled_media_is_never_imported(self):
        reply={"status":"success","published":False,"generation_type":"combined",
               "media":{"type":"video","url":"https://cdn.example/out"},"content":RESPONSE["content"]}
        found={}
        def handler(req):
            body=json.loads(req.content)
            self.assertEqual((body["image_enabled"],body["video_enabled"]),(True,False))
            return httpx.Response(200,json=reply)
        with patch.dict(os.environ,{"ONEINFER_IMAGE_ENABLED":"true"}):
            variants,message=await w.invoke(OPTIONS,transport=httpx.MockTransport(handler),media=found)
        self.assertEqual((len(variants),found),(3,{}))
        self.assertIn("switched off",message)

    @patch.dict(os.environ,{"ONEINFER_IMAGE_ENABLED":"true","ONEINFER_VIDEO_ENABLED":"on"})
    async def test_generated_media_is_downloaded_into_the_job(self):
        for kind in ("image","video"):
            reply={"status":"success","published":False,"generation_type":kind,"media":{"type":kind,"url":"https://cdn.example/out"}}
            found={}
            await w.invoke(OPTIONS,transport=httpx.MockTransport(lambda req:httpx.Response(200,json=reply)),media=found)
            self.assertEqual(found,{"type":kind,"url":"https://cdn.example/out"})
        reply={"status":"success","published":False,"generation_type":"combined",
               "media":{"type":"image","url":"https://cdn.example/out"},"content":RESPONSE["content"]}
        transport=httpx.MockTransport(lambda req:httpx.Response(200,json=reply))
        real=w.invoke
        async def call(options,attachment,media):return await real(options,attachment,transport,media)
        with tempfile.TemporaryDirectory() as folder:
            job={"kind":"auto","owner":1,"dir":SimpleNamespace(name=folder)}
            async def fetch(url,path):Image.new("RGB",(20,20)).save(path,"PNG")
            with patch.object(w,"invoke",new=call),patch.object(a,"download",new=fetch),patch.object(a,"video_allowance_left",return_value=True):
                await a.generate(job,OPTIONS|{"kind":"auto"})
            self.assertEqual((job["kind"],job["media"].suffix),("image",".jpg"))
            self.assertEqual(len(job["variants"]),3)
        self.assertIsNone(w.media_of({"media":{"type":"image","url":"http://cdn.example/x"}}))

    def test_chat_reply_and_recommendations(self):
        variants,reply=w.parse_result({"status":"success","published":False,"generation_type":"chat","reply":"Hi! <b>Post or reel?</b>"})
        self.assertEqual((variants,reply),({},"Hi! bPost or reel?/b"))
        one={"status":"success","published":False,"generation_type":"content","reply":"Here is your reel.",
             "content":{"instagram":{"title":"T","caption":"C","hashtags":["x"]}},"recommendations":["Hook in 3 seconds"]}
        variants,reply=w.parse_result(one)
        self.assertEqual(list(variants),["instagram"])
        self.assertEqual(reply,"Here is your reel.\n\nRecommendations:\n• Hook in 3 seconds")
        with self.assertRaises(w.WorkflowError):
            w.parse_result({"status":"success","published":False,"generation_type":"chat"})

    def test_media_and_invalid_output(self):
        for kind in ("video","image","combined"):
            variants,reply=w.parse_result({"status":"success","published":False,"generation_type":kind})
            self.assertEqual(variants,{})
            self.assertIn("no usable image or video",reply)
        for bad in ({"run_id":"x","status":"queued"},RESPONSE|{"published":True},
                    RESPONSE|{"content":{"facebook":{"post_text":""}}},RESPONSE|{"status":"failure"},[]):
            with self.subTest(bad=bad),self.assertRaises(w.WorkflowError):
                w.parse_result(bad)

    async def test_exact_request_without_api_key(self):
        calls=[]
        def handler(req):
            calls.append(req)
            self.assertEqual(req.method,"POST")
            self.assertEqual(str(req.url),URL)
            self.assertNotIn("authorization",req.headers)
            self.assertEqual(json.loads(req.content),OPTIONS|{"platforms":list(w.PLATFORMS),"image_enabled":False,"video_enabled":False})
            return httpx.Response(200,json=RESPONSE)
        variants,_=await w.invoke(OPTIONS,transport=httpx.MockTransport(handler))
        self.assertEqual(len(calls),1)
        self.assertEqual(len(variants),3)

    async def test_auth_context_attachment_text_only(self):
        def handler(req):
            self.assertEqual(req.headers["authorization"],"Bearer secret-test")
            body=json.loads(req.content)
            self.assertEqual(set(body),{"prompt","platforms","image_enabled","video_enabled"})
            self.assertIn("Previous chat context",body["prompt"])
            self.assertIn("Latest request",body["prompt"])
            self.assertIn("attached their own media locally",body["prompt"])
            return httpx.Response(200,json=RESPONSE)
        with patch.dict(os.environ,{"ONEINFER_WORKFLOW_TOKEN":"secret-test"}):
            await w.invoke(OPTIONS|{"context":[{"prompt":"Old","reply":"Prior response"}]},True,httpx.MockTransport(handler))

    async def test_http_errors_redact_secrets(self):
        for code in (302,400,401,402,403,404,422,429,500):
            with self.subTest(code=code),self.assertRaises(w.WorkflowError) as err:
                await w.invoke(OPTIONS,transport=httpx.MockTransport(lambda req:httpx.Response(code,text=URL)))
            self.assertNotIn(URL,str(err.exception))
        with self.assertRaisesRegex(w.WorkflowError,"valid JSON"):
            await w.invoke(OPTIONS,transport=httpx.MockTransport(lambda req:httpx.Response(200,text="oops")))
        with self.assertRaisesRegex(w.WorkflowError,"response size"):
            await w.invoke(OPTIONS,transport=httpx.MockTransport(lambda req:httpx.Response(200,content=b"x"*(w.MAX_RESPONSE+1))))
        with self.assertRaisesRegex(w.WorkflowError,"did not return"):
            await w.invoke(OPTIONS,transport=httpx.MockTransport(lambda req:httpx.Response(202,json={"run_id":"x","status":"queued"})))
        with self.assertRaisesRegex(w.WorkflowError,"timed out") as err:
            def fail(req):raise httpx.ReadTimeout(URL,request=req)
            await w.invoke(OPTIONS,transport=httpx.MockTransport(fail))
        self.assertNotIn(URL,str(err.exception))

    async def test_generate_uses_only_workflow(self):
        job={"kind":"auto","id":"test"}
        with patch.object(w,"invoke",new=AsyncMock(return_value=w.parse_result(RESPONSE))) as invoke,patch.object(a,"request",new=AsyncMock()) as direct:
            await a.generate(job,OPTIONS|{"kind":"auto"})
            invoke.assert_awaited_once()
            direct.assert_not_awaited()
        self.assertEqual(job["kind"],"text")
        self.assertEqual(job["copy"]["caption"],"Facebook post")
        self.assertEqual(len(job["variants"]),3)
        with patch.object(w,"invoke",new=AsyncMock(return_value=w.parse_result(RESPONSE))):
            attached={"kind":"auto","attachment":"photo.jpg","attachment_kind":"image"}
            await a.generate(attached,OPTIONS|{"kind":"auto"})
            self.assertTrue(attached["reused_attachment"])
            self.assertEqual(attached["media"],"photo.jpg")

    async def test_explicit_media_request_blocked(self):
        with self.assertRaisesRegex(a.AgentError,"content generation only"):
            await a.start(1,2,{"kind":"image","nonce":"a"*32})
