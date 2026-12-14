import unittest
import tempfile
from pathlib import Path
from fastapi.testclient import TestClient
import main as m

class Checks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        m.database = Path(tmp.name)/"test.db"
        m.keys = {m.fingerprint(k) for k in ("one","two")}
        m.hits.clear()
        m.limit = 60
        self.c = TestClient(m.app,base_url="http://testserver/light/")
        self.c.headers["X-API-Key"]="one"

    def test_keys(self):
        for headers in ({},{"X-API-Key":"bad"}):
            self.assertEqual(TestClient(m.app).get("/light/cities",headers=headers).status_code,401)
        self.assertEqual(self.c.get("cities").status_code,200)

    def test_limit(self):
        m.limit=1
        self.c.get("cities")
        self.assertEqual(self.c.get("cities").status_code,429)
        self.assertEqual(self.c.get("cities",headers={"X-API-Key":"two"}).status_code,200)

    def test_week(self):
        from unittest.mock import patch
        daily={"sunrise":["2026-05-01T06:20"]*7,"sunset":["2026-05-01T20:25"]*7,
               "precipitation_probability_max":[90,20,50,80,90,70,40]}
        with patch.object(m.httpx,"get",return_value=m.httpx.Response(200,
                request=m.httpx.Request("GET","https://example.org"),json={"daily":daily})):
            self.assertEqual(m.best("Львів")["rain"],20)
            self.assertEqual(m.week("Львів")[0]["evening"],"19:40")
        with patch.object(m.httpx,"get",side_effect=m.httpx.ConnectError("offline")):
            self.assertEqual(self.c.get("week",params={"city":"Львів"}).status_code,503)

    def test_plans(self):
        data=dict(city="Львів",day="2026-12-18",moment="09:20",note="Парк")
        c=self.c
        self.assertEqual(c.post("plans",json=data).status_code,201)
        self.assertEqual(c.get("plans/1",headers={"X-API-Key":"two"}).status_code,404)
        data["note"]="Площа"
        self.assertEqual(c.put("plans/1",json=data).json()["note"],"Площа")
        self.assertEqual(c.patch("plans/1/done?done=true").status_code,200)
        self.assertEqual(c.get("stats").json()["done"],1)
        self.assertEqual(c.delete("plans/1").status_code,200)
        self.assertEqual(c.get("plans").json(),[])
        self.assertEqual(c.post("plans",json={}).status_code,422)

    def test_routes(self):
        c=TestClient(m.app)
        for path in ("","docs","health","version","openapi.json"):
            self.assertEqual(c.get("/light/"+path).status_code,200)
        count=0
        for path,methods in c.get("/light/openapi.json").json()["paths"].items():
            if path in ("/light/health","/light/version"):
                continue
            for method in methods:
                count+=1
                url=path.replace("{id}","1")
                self.assertEqual(c.request(method,url).status_code,401)
                self.assertEqual(c.request(method,url,headers={"X-API-Key":"bad"}).status_code,401)
        self.assertEqual(count,10)
