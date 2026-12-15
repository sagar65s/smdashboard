from unittest import TestCase
from unittest.mock import patch
import httpx,os,secrets
from test_studio import client
def resp(code=200,**fields):
    return httpx.Response(code,json=fields)
class Links(TestCase):
 def setUp(self):
    self.c=client()
    self.enterContext(patch.dict("main.attempts",clear=True))
    self.enterContext(patch.dict(os.environ,FIREBASE_API_KEY="demo-key"))
    self.enterContext(patch("identity.firebase"))
    self.post=self.enterContext(patch("identity.httpx.post"))
    self.post.side_effect=[resp(idToken="mock-token"),resp(email="demo@example.com")]
    self.data=dict(email="demo@example.com",password="demo-password",accepted=True)
    self.claims={"uid":secrets.token_hex(8),"email":"demo@example.com","email_verified":False,"firebase":{"sign_in_provider":"password"}}
    self.verify=self.enterContext(patch("identity.auth.verify_id_token",return_value=self.claims))
 def test_register(self):
    r=self.c.post("/auth/register",json=self.data)
    assert r.is_success and 'mock-token' not in r.text and "crux" not in r.cookies
    assert self.c.get("/workspaces").status_code==401
    a,b=self.post.call_args_list
    assert a.args[0].endswith("accounts:signUp") and b.args[0].endswith("accounts:sendOobCode")
    assert b.kwargs["json"]==dict(requestType="VERIFY_EMAIL",idToken="mock-token",continueUrl="https://smdashboard-1vhv.onrender.com/")
 def test_password_required_resend(self):
    self.post.side_effect=[resp(400,error={"message":"INVALID_LOGIN_CREDENTIALS"})]
    assert self.c.post("/auth/resend",json=self.data).status_code==403 and self.post.call_count==1
 def test_resend(self):
    assert self.c.post("/auth/resend",json=self.data).is_success
    assert self.post.call_args_list[0].args[0].endswith('signInWithPassword')
    assert self.post.call_args.kwargs['json']['requestType']=='VERIFY_EMAIL'
 def test_reset(self):
    self.post.side_effect=[resp(400,error={"message":"EMAIL_NOT_FOUND"})]
    assert self.c.post("/auth/reset",json=self.data).is_success
    body=self.post.call_args.kwargs['json']
    assert body["requestType"]=="PASSWORD_RESET" and "password" not in body
 def test_no_unverified_login(self):
    assert self.c.post("/auth/login",json=dict(self.data,email_verified=True)).status_code==403
    assert self.c.get("/workspaces").status_code==401
 def test_blocked_domain(self):
    self.post.side_effect=[resp(idToken="mock"),resp(400,error={"message":"UNAUTHORIZED_DOMAIN"})]
    r=self.c.post("/auth/register",json=self.data)
    assert r.status_code==503 and "Authorized domains" in r.text
 def test_existing(self):
    self.post.side_effect=[resp(400,error={"message":"EMAIL_EXISTS"})]
    assert self.c.post("/auth/register",json=self.data).status_code==409
 def test_no_consent(self):
    assert self.c.post("/auth/register",json=dict(self.data,accepted=False)).status_code==400
    self.post.assert_not_called()
 def test_quota(self):
    self.post.side_effect=[resp(idToken="mock"),resp(400,error={"message":"QUOTA_EXCEEDED"})]
    assert self.c.post("/auth/register",json=self.data).status_code==429
 def test_retired(self):
    for action in ("verify","send-code"):
        assert self.c.post("/auth/"+action,json=self.data).status_code==403
    self.post.assert_not_called()
