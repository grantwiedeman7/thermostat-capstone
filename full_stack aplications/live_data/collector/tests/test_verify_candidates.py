import asyncio
import unittest
import httpx
from verify_candidates import verify, proposed_identity

def row(mac, ip, ap='TaraApts-105'):
    return dict(mac=mac, ip=ip, apname=ap, state='Run', source_at=100)

class DiscoveryTests(unittest.TestCase):
    def run_feed(self, feed, names, approved=()):
        def handler(request):
            reply = names.get(request.url.host)
            if reply is None: raise httpx.ConnectError('offline')
            if isinstance(reply, int) and 100 <= reply <= 599: return httpx.Response(reply)
            return httpx.Response(200, json={'name': reply, 'spacetemp': 72.0})
        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                return await verify(feed, list(approved), client=client)
        return asyncio.run(run())

    def test_shared_ap_and_nonresponse_all_reported(self):
        feed = {str(i): row(str(i), f'192.168.1.{i}') for i in range(1, 4)}
        results = self.run_feed(feed, {'192.168.1.1':'105 Tara','192.168.1.2':'106 Tara'})
        self.assertEqual(len(results), 3)
        self.assertEqual(sorted(x['status'] for x in results), ['connection_failure','verified_proposal','verified_proposal'])

    def test_duplicate_id_and_existing_identity_conflict(self):
        feed = {str(i): row(str(i), f'192.168.1.{i}') for i in (1, 2)}
        results = self.run_feed(feed, {'192.168.1.1':'105 Tara','192.168.1.2':'105 Tara'})
        self.assertEqual([r['status'] for r in results], ['identity_conflict'] * 2)
        result = self.run_feed({'1': feed['1']}, {'192.168.1.1':'105 Tara'},
                               [{'thermostat_id':'T105','mac_address':'other'}])
        self.assertEqual(result[0]['status'], 'identity_conflict')

    def test_unusual_name_and_new_ip_same_mac(self):
        self.assertIsNone(proposed_identity('Tara Hall'))
        result = self.run_feed({'1': row('1', '192.168.1.9')}, {'192.168.1.9':'105 Tara'},
                               [{'thermostat_id':'T105','mac_address':'1'}])
        self.assertEqual(result[0]['status'], 'verified_proposal')

    def test_number_only_name_proposes_same_stable_identity(self):
        self.assertEqual(proposed_identity('603'), proposed_identity('603 Tara'))
        self.assertIsNone(proposed_identity('603 Other'))
        result = self.run_feed({'1': row('1', '192.168.1.9')}, {'192.168.1.9': 603})
        self.assertEqual(result[0]['status'], 'verified_proposal')
        self.assertEqual(result[0]['thermostat_id'], 'T603')
        self.assertEqual(result[0]['api_name'], '603')

if __name__ == '__main__': unittest.main()
