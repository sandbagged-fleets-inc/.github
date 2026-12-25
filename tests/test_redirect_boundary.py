import io
import unittest
import urllib.error
import urllib.request
from email.message import Message
from types import SimpleNamespace
from unittest.mock import patch

from scripts import update_org_profile as profile


class RedirectBoundaryTests(unittest.TestCase):
    def test_api_redirect_cannot_forward_mock_authorization(self):
        req = urllib.request.Request(profile.API + '/repos/fixture/project',
                                     headers={'Authorization':'Bearer synthetic-only'})
        headers = Message()
        headers['Location'] = 'https://redirect.invalid/sink'
        with (
            patch.object(profile.HTTP_OPENER, 'open', side_effect=AssertionError('followed redirect')),
            self.assertRaises(urllib.error.HTTPError) as error,
        ):
            profile.HTTP_OPENER.error('http', req, io.BytesIO(), 302, 'redirect', headers)
        self.assertEqual(error.exception.code,302)
        error.exception.close()

    def test_fixed_api_host_and_owner_cli_invocation_shape(self):
        for path in ('//redirect.invalid/a','/\\redirect.invalid/a','/repos/item#fragment','/repo\r\nheader'):
            with self.assertRaises(ValueError):
                profile.get(path)
        with patch.object(profile,'USE_GH_CLI',True), patch.object(profile,'GH_EXECUTABLE','/fixture/gh'), \
             patch.object(profile.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout='{}',stderr='')) as run:
            self.assertEqual(profile.get('/repos/fixture/project',private=True),{})
        self.assertEqual(run.call_args.args[0],['/fixture/gh','api','--hostname','github.com','--method','GET','--','/repos/fixture/project'])
        self.assertNotIn('shell',run.call_args.kwargs)


if __name__ == '__main__':
    unittest.main()
