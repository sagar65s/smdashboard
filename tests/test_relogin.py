import secrets, unittest, os
from unittest.mock import patch
import httpx
from test_studio import client, db
class ReturnLogin(unittest.TestCase):
 def setUp(self):
    self.c = client()
    self.enterContext(patch.dict("main.attempts",clear=True))
    self.enterContext(patch.dict(os.environ,FIREBASE_API_KEY="mock-key"))
    self.enterContext(patch("identity.firebase"))
    self.post=self.enterContext(patch("identity.httpx.post",return_value=httpx.Response(200,json={"idToken":"mock"},request=httpx.Request("POST","https://mock.test"))))
    self.uid=secrets.token_hex(16)
    self.email=self.uid+"@example.org"
    self.claims={"uid":self.uid,"email":self.email,"email_verified":True,"firebase":{"sign_in_provider":"password"}}
    self.verify=self.enterContext(patch("identity.auth.verify_id_token",return_value=self.claims))
 def login(self):
    return self.c.post("/auth/login",json={"email":self.email,"password":"example12345"})
 def test_fresh_storage(self):
    r=self.login()
    self.assertEqual(r.status_code,200,r.text)
    self.assertIn("Secure",r.headers["set-cookie"])
    self.assertIn("HttpOnly",r.headers["set-cookie"])
    self.assertEqual(self.c.get("/workspaces").json(),[])
    self.assertTrue(self.verify.call_args.kwargs["check_revoked"])
    with db() as con:
        self.assertEqual(con.execute("select admin from users where firebase_uid=?",(self.uid,)).fetchone()[0],0)
 def test_existing_session(self):
    self.assertEqual(self.login().status_code,200)
    w=self.c.post("/workspaces",json={"name":"Preserved"}).json()
    self.c.post("/auth/logout",json={})
    self.assertEqual(self.c.get("/workspaces").status_code,401)
    self.assertEqual(self.login().status_code,200)
    self.assertEqual(self.c.get("/workspaces").json()[0]["id"],w["id"])
 def test_reassigned_email(self):
    with db() as con:
        con.execute("insert into users(email,firebase_uid) values(?,?)",(self.email,"other-uid"))
    self.assertEqual(self.login().status_code,403)
    self.assertEqual(self.c.get("/workspaces").status_code,401)
 def test_legacy_not_merged(self):
    with db() as con:
        con.execute("insert into users(email,password) values(?,?)",(self.email,"old"))
    self.assertEqual(self.login().status_code,409)
 def test_disabled(self):
    with db() as con:
        con.execute("insert into users(email,firebase_uid,blocked) values(?,?,1)",(self.email,self.uid))
    self.assertEqual(self.login().status_code,403)
 def test_email_unverified(self):
    self.claims["email_verified"]=False
    self.assertEqual(self.login().status_code,403)
 def test_wrong_password(self):
    self.post.return_value=httpx.Response(400,json={"error":{"message":"INVALID_LOGIN_CREDENTIALS"}})
    self.assertEqual(self.login().status_code,403)
    self.verify.assert_not_called()
 def test_wrong_provider(self):
    self.claims["firebase"]["sign_in_provider"]="google.com"
    self.assertEqual(self.login().status_code,403)
 def test_disabled_password_provider(self):
    self.post.return_value=httpx.Response(400,json={"error":{"message":"OPERATION_NOT_ALLOWED"}})
    self.assertEqual(self.login().status_code,503)
