from contextlib import closing
import base64
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Response
from app import app


def handler(event, context):
    http = event['requestContext']['http']
    headers = dict(event.get('headers') or {})
    headers.pop('content-length', None)
    if event.get('cookies'):
        headers['cookie'] = '; '.join(event['cookies'])
    body = event.get('body') or ''
    raw = base64.b64decode(body) if event.get('isBase64Encoded') else body.encode()
    with closing(EnvironBuilder(path=event['rawPath'], base_url='https://'+event['requestContext']['domainName'],
                        method=http['method'], headers=headers, data=raw,
                        environ_overrides={'REMOTE_ADDR':http['sourceIp']})) as builder:
        with closing(Response.from_app(app,builder.get_environ())) as response:
            return dict(statusCode=response.status_code, isBase64Encoded=True,
                        headers={k:v for k,v in response.headers if k.lower() not in
                                 ('set-cookie','content-length','transfer-encoding','connection')},
                        cookies=response.headers.getlist('Set-Cookie'),
                        body=base64.b64encode(response.data).decode())
