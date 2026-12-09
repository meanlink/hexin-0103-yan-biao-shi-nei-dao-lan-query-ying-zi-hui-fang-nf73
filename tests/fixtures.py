"""Build isolated operating state for an inspected campus."""
import unittest
from domain import seed
from runtime.storage import connect


class CampusTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(":memory:")
        self.addCleanup(self.conn.close)
        seed.seed(self.conn)
        self.at = seed.NOW
        self.campus = seed.CAMPUS
        self.book = seed.BOOK
        self.base = seed.CONTROL
        self.safe = seed.SAFE
        self.bad = seed.UNSAFE
        self.close_ramp = {"passage":"RAMP","expected":1,"at":self.at+1,"note":"Floor repair"}
        self.refit = {"passage":"RAMP","campus":self.campus,"expected":1,"at":self.at+5,
                      "expires":self.at+4500,"note":"Watch supervisor shifted the lift door",
                      "width_cm":200,"stairs":False,"lift":True,"segment":"east gallery museum lift ramp stairs bypass"}
        self.observation = {"trace":"TEST-TRACE","book":self.book,"scenario":"a1","control":self.base,
                            "shadow":self.safe,"at":self.at,"query":"gallery stairs"}

    def comparison(self, proposal=None, key="EVAL"):
        return {"comparison":key,"book":self.book,"control":self.base,"shadow":proposal or self.safe,
                "start":self.at-30,"end":self.at+20}
