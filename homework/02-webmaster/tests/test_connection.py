import json
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import Mock,patch

SKILL=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SKILL))
import connect


class ConnectionAcceptance(unittest.TestCase):
    def setUp(self):
        guard=patch.object(socket.socket,'connect',side_effect=AssertionError('Network forbidden'))
        guard.start()
        self.addCleanup(guard.stop)
        parent=SKILL.parents[1]/'tmp'/'webmaster_connection_2026-11-23'
        parent.mkdir(parents=True,exist_ok=True)
        self.folder=Path(tempfile.mkdtemp(prefix='test_',dir=parent))
        self.assertTrue(self.folder.resolve().is_relative_to(parent.resolve()))

    def config(self):
        path=self.folder/'.env'
        path.write_text('# local fixture\nYANDEX_WEBMASTER_TOKEN=offline_fixture_value\nYANDEX_WEBMASTER_USER_ID=\nEXTRA=keep\n',encoding='utf-8')
        return path

    def test_empty_access_stops_before_api(self):
        path=self.folder/'.env'
        path.write_text('YANDEX_WEBMASTER_TOKEN=\n',encoding='utf-8')
        with patch.object(connect,'api_json',side_effect=AssertionError('API must not run')):
            with self.assertRaises(connect.SetupError):
                connect.connect(path)

    def test_success_saves_id_without_exposing_token_or_other_sites(self):
        path=self.config()
        replies=[{'user_id':123},{'hosts':[
            {'host_id':'https:vorota-vam.ru:443','ascii_host_url':'https://vorota-vam.ru/','verified':True},
            {'host_id':'https:unrelated.test:443','ascii_host_url':'https://unrelated.test/','verified':True}]}]
        with patch.object(connect,'api_json',side_effect=replies) as api:
            result=connect.connect(path)
        self.assertEqual(api.call_count,2)
        self.assertEqual(result['project_hosts'][0]['domain'],'vorota-vam.ru')
        self.assertEqual(len(result['project_hosts']),1)
        self.assertNotIn('offline_fixture_value',json.dumps(result))
        saved=path.read_text(encoding='utf-8')
        self.assertIn('YANDEX_WEBMASTER_USER_ID=123',saved)
        self.assertIn('YANDEX_WEBMASTER_TOKEN=offline_fixture_value',saved)
        self.assertIn('EXTRA=keep',saved)

    def test_changed_file_is_not_overwritten(self):
        path=self.config()
        initial=path.read_bytes()
        path.write_text('user changed file',encoding='utf-8')
        with self.assertRaises(connect.SetupError):
            connect.save_user_id(path,initial,123)
        self.assertEqual(path.read_text(encoding='utf-8'),'user changed file')

    def test_http_error_does_not_expose_body_or_token(self):
        response=Mock(status_code=401,text='offline_fixture_value')
        with patch.object(connect.requests,'get',return_value=response) as request:
            with self.assertRaises(connect.SetupError) as failure:
                connect.api_json('/user','offline_fixture_value')
        self.assertNotIn('offline_fixture_value',str(failure.exception))
        self.assertFalse(request.call_args.kwargs['allow_redirects'])

    def test_invalid_user_id_does_not_change_config(self):
        for user in [True,None,'not-an-id']:
            path=self.config()
            initial=path.read_bytes()
            with patch.object(connect,'api_json',return_value={'user_id':user}):
                with self.assertRaises(connect.SetupError):
                    connect.connect(path)
            self.assertEqual(path.read_bytes(),initial)

    def test_unverified_site_not_reported_as_ready(self):
        path=self.config()
        with patch.object(connect,'api_json',side_effect=[{'user_id':123},{'hosts':[{'ascii_host_url':'https://vorota-vam.ru/','verified':False}]}]):
            result=connect.connect(path)
        self.assertFalse(result['project_sites_available'])


if __name__=='__main__':
    unittest.main(verbosity=2)
