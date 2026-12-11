import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch

import gdrive_client as c
import run


class DriveTests(unittest.TestCase):
    def test_missing_credentials_never_launch_browser_or_requests(self):
        with tempfile.TemporaryDirectory() as d, patch.object(c,'TOKEN_PATH',Path(d)/'token.json'), \
             patch.object(c.InstalledAppFlow,'from_client_secrets_file') as oauth, \
             patch.object(c,'build') as build, self.assertRaises(c.DriveError):
            c.build_service()
        oauth.assert_not_called();build.assert_not_called()

    def test_upload_plan_is_local_and_does_not_build_service(self):
        with tempfile.TemporaryDirectory() as d, patch.object(c,'build_service') as service:
            p=Path(d)/'report.txt';p.write_text('example',encoding='utf-8')
            output=io.StringIO()
            with contextlib.redirect_stdout(output):code=run.main(['upload',str(p),'--folder','example'])
            plan=json.loads(output.getvalue());self.assertEqual(code,0)
            self.assertEqual(plan['network_requests'],0)
            self.assertEqual(plan['files'][0]['bytes'],7);service.assert_not_called()

    def test_credentials_cannot_be_upload_sources(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'token.json';p.write_text('{}',encoding='utf-8')
            with self.assertRaises(c.DriveError):run.local_files([str(p)])

    def test_mutations_require_explicit_switch_before_api(self):
        service=Mock()
        for fn,args in [(c.find_or_create_folder,('folder',)),(c.upload_file,(Path('report.txt'),'folder')),
                        (c.share_anyone,('file',))]:
            with self.assertRaises(c.DriveError):fn(service,*args)
        service.files.assert_not_called();service.permissions.assert_not_called()

    def test_folder_lookup_is_in_root_and_escaped(self):
        service=Mock();service.files().list().execute.return_value={'files':[]}
        service.files().create().execute.return_value={'id':'folder'}
        c.find_or_create_folder(service,"O'Reilly",allow_writes=True)
        query=service.files().list.call_args.kwargs['q']
        self.assertIn("'root' in parents",query);self.assertIn("O\\'Reilly",query)

    def test_duplicate_folders_are_not_silently_chosen(self):
        service=Mock();service.files().list().execute.return_value={'files':[{'id':'a'},{'id':'b'}]}
        with self.assertRaises(c.DriveError):c.find_or_create_folder(service,'name',allow_writes=True)
        service.files().create.assert_not_called()

    def test_partial_list_is_not_used_for_upload_matching(self):
        service=Mock();service.files().list().execute.return_value={'files':[{'id':'a'}],'nextPageToken':'next'}
        with self.assertRaises(c.DriveError):c.list_files(service,'folder',limit=1)

    def test_unchanged_binary_does_not_update(self):
        service=Mock()
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'report.txt';p.write_text('same',encoding='utf-8')
            with patch.object(c,'list_files',return_value=[{'id':'f','name':p.name,'md5Checksum':c.md5_of(p)}]):
                result=c.upload_file(service,p,'folder',allow_writes=True)
        self.assertEqual(result['status'],'без изменений');service.files.assert_not_called()

    def test_conversion_does_not_overwrite_incompatible_object(self):
        service=Mock()
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'report.xlsx';p.write_bytes(b'example')
            with patch.object(c,'list_files',return_value=[{'id':'f','name':'report.xlsx','mimeType':c.MIME_BY_EXT['.xlsx']}]),self.assertRaises(c.DriveError):
                c.upload_file(service,p,'folder',convert=True,allow_writes=True)
        service.files.assert_not_called()

    def test_download_cannot_escape_directory(self):
        service=Mock();service.files().get().execute.return_value={'name':'../outside.txt','mimeType':'text/plain'}
        with tempfile.TemporaryDirectory() as d,self.assertRaises(c.DriveError):
            c.download_file(service,'file',Path(d))

    def test_download_preserves_existing_local_file(self):
        service=Mock();service.files().get().execute.return_value={'name':'keep.txt','mimeType':'text/plain'}
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'keep.txt';p.write_text('keep',encoding='utf-8')
            with self.assertRaises(c.DriveError):c.download_file(service,'file',Path(d))
            self.assertEqual(p.read_text(encoding='utf-8'),'keep')

    def test_share_is_idempotent_and_does_not_reduce_broader_permission(self):
        service=Mock();service.permissions().list().execute.return_value={'permissions':[{'type':'anyone','role':'reader'}]}
        service.files().get().execute.return_value={'webViewLink':'https://example.com/'}
        self.assertEqual(c.share_anyone(service,'file',allow_writes=True),'https://example.com/')
        service.permissions().create.assert_not_called()
        service.permissions().list().execute.return_value={'permissions':[{'type':'anyone','role':'writer'}]}
        with self.assertRaises(c.DriveError):c.share_anyone(service,'file',allow_writes=True)


if __name__=='__main__':unittest.main()
