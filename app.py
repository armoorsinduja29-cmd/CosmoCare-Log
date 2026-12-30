import json
import os
import secrets
import boto3
from flask import Flask, request, session, abort
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
table = boto3.resource("dynamodb").Table(os.environ["TABLE"])

def signing_key():
    if os.getenv("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    result = table.update_item(
        Key={"name": "internal:session-key"},
        UpdateExpression="SET signingKey = if_not_exists(signingKey, :generated)",
        ExpressionAttributeValues={":generated": secrets.token_hex(32)},
        ReturnValues="ALL_NEW")
    return result["Attributes"]["signingKey"]

app.config.update(
    SECRET_KEY=signing_key(),
    SESSION_COOKIE_SAMESITE="Strict",
    SESSION_COOKIE_SECURE=True,
    MAX_CONTENT_LENGTH=300000,
)
if len(app.secret_key) < 32:
    raise RuntimeError("Set SECRET_KEY to a random secret of at least 32 characters")
@app.after_request
def protect(response):
    response.headers.update({"Cache-Control":"no-store","X-Content-Type-Options":"nosniff",
        "Content-Security-Policy":"default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'"})
    return response

@app.get("/version")
def version():
    return {"version":"3.3","features":["profile","registered name","product list","automatic images","delete products","email reminders","night routine","account activity"]}

@app.get("/")
@app.get("/login")
@app.get("/register")
@app.get("/profile")
def home():
    return app.send_static_file("index.html")

def fetch(name):
    return table.get_item(Key={"name":name}, ConsistentRead=True).get("Item")

import hashlib
import hmac
import re
import time
from botocore.exceptions import ClientError

import base64

# Cognito verifies inbox ownership only. Keep existing DynamoDB login accounts.
identity = boto3.client("cognito-idp")
client_id = os.environ["CLIENT_ID"]
client_secret = os.environ["CLIENT_SECRET"].encode()


def verify_email(email, code=None):
    proof = hmac.new(client_secret, (email + client_id).encode(), hashlib.sha256)
    args = dict(ClientId=client_id, Username=email,
                SecretHash=base64.b64encode(proof.digest()).decode())
    try:
        if code is not None:
            identity.confirm_sign_up(**args, ConfirmationCode=code)
            return
        try:
            identity.sign_up(**args, Password=secrets.token_hex(32)+'Az1!',
                             UserAttributes=[dict(Name='email', Value=email)])
        except identity.exceptions.UsernameExistsException:
            identity.resend_confirmation_code(**args)
    except ClientError as error:
        reason = error.response['Error']['Code']
        if reason in ('TooManyRequestsException','LimitExceededException','TooManyFailedAttemptsException'):
            abort(429)
        if reason in ('CodeMismatchException','ExpiredCodeException','NotAuthorizedException','UserNotFoundException'):
            abort(403)
        if reason == 'InvalidParameterException':
            abort(400)
        abort(503)


conflict = table.meta.client.exceptions.ConditionalCheckFailedException
app.config["PERMANENT_SESSION_LIFETIME"] = 8 * 3600


def digest(value):
    return hmac.new(app.secret_key.encode(), value.encode(), hashlib.sha256).hexdigest()


def throttle(key, seconds, limit):
    now = int(time.time())
    # Enable DynamoDB TTL on expiresAt for temporary counters.
    key = 'limit:' + digest(f'{key}:{now // seconds}')
    try:
        table.update_item(Key={'name': key},
            UpdateExpression='SET expiresAt=:expiry ADD attempts :one',
            ConditionExpression='attribute_not_exists(attempts) OR attempts < :limit',
            ExpressionAttributeValues={':expiry': now+seconds*2, ':one': 1, ':limit': limit})
    except conflict:
        abort(429)


def clean_name(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 60:
        abort(400)
    return value.strip()


def authenticate(body, action):
    email = body.get('name')
    if not isinstance(email, str):
        abort(400)
    email = email.strip().lower()
    if len(email)>254 or not re.fullmatch(r"[a-z0-9._%+\-]{1,64}@[a-z0-9\-]+(?:\.[a-z0-9\-]+)*\.[a-z]{2,63}",email):
        abort(400)
    key = 'verified:' + hashlib.sha256(email.encode()).hexdigest()
    if action == 'send':
        throttle('send:'+email, 60, 1)
        throttle('hour:'+email, 3600, 5)
        throttle('source:'+str(request.remote_addr), 3600, 10)
        if not (fetch(key) or {}).get('verified'):
            verify_email(email)
        return None

    password = body.get('password')
    if not isinstance(password,str) or not 8 <= len(password) <= 128:
        abort(400)
    if action == 'register':
        display = clean_name(body.get('displayName'))
        code = body.get('code')
        if not isinstance(code,str) or not re.fullmatch('[0-9]{6}',code):
            abort(400)
        throttle('confirm:'+email, 600, 5)
        if (fetch(key) or {}).get('verified'):
            abort(403)
        verify_email(email, code)
        try:
            table.put_item(Item=dict(name=key,email=email,verified=True,
                                     password=generate_password_hash(password),data=json.dumps({'displayName': display}),rev=0),
                           ConditionExpression='attribute_not_exists(verified)')
        except conflict:
            abort(403)
    else:
        throttle('login:'+email, 300, 12)
        row = fetch(key)
        if not row or not row.get('verified') or not check_password_hash(row['password'],password):
            abort(403)
    session.clear()
    session.permanent = True
    session['verified_id'] = key
    return key


from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def schedules(data):
    result = []
    done = data.get('done', {})
    products = data.get('products', [])
    if not isinstance(products,list) or not isinstance(done,dict):
        abort(400)
    for p in products:
        if not isinstance(p,dict):
            abort(400)
        if not p.get('mailTime'):
            continue
        if not all(isinstance(p.get(k),str) for k in ('id','name','slot','zone','mailTime')):
            abort(400)
        slot = p['slot']
        if slot not in ('Morning','Evening','Night') or not p.get(slot):
            abort(400)
        if not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]',p['mailTime']):
            abort(400)
        if not re.fullmatch(r'[a-zA-Z0-9-]{1,64}',p['id']) or len(p['zone'])>80:
            abort(400)
        try:
            day = datetime.now(ZoneInfo(p['zone'])).date().isoformat()
        except (ValueError,ZoneInfoNotFoundError):
            abort(400)
        title = ' '.join(p['name'].split())[:80]
        if not title or len(result)>=20:
            abort(400, 'Check product name or reminder limit')
        result.append(dict(id=p['id'],title=title,slot=slot,zone=p['zone'],time=p['mailTime'],
            completed=day if done.get(day+slot+p['id']) else ''))
    return result


def record_event(row, action):
    stamp = datetime.now(timezone.utc)
    activity = boto3.resource('dynamodb').Table(os.environ['ACTIVITY'])
    activity.put_item(Item=dict(account=row['name'], eventId=stamp.isoformat()+'-'+secrets.token_hex(6),
        email=row['email'], fullName=json.loads(row['data']).get('displayName',''),
        event=action, occurredAt=stamp.isoformat(),expiresAt=int(stamp.timestamp())+90*86400))


@app.route("/api",methods=["GET","POST"])
def profile():
    key = session.get('verified_id')
    if request.method == "POST":
        body = request.get_json()
        if not isinstance(body,dict):
            abort(400)
        action = body.get("action")
        if action == "logout":
            session.clear()
            return {}
        if action in ('send','register','login'):
            key = authenticate(body,action)
            if action == 'send':
                return {}
        elif action != 'save':
            abort(400)
    row = fetch(key) if key else None
    if not row or row.get('verified') is not True:
        session.clear()
        if request.method == 'POST':
            abort(401)
        return {}
    if request.method == 'POST' and action == 'save':
        if body.get('name') != row['email']:
            abort(409)
        if not isinstance(body.get('data'),dict) or type(body.get('rev')) is not int:
            abort(400)
        if 'displayName' in body['data']:
            body['data']['displayName'] = clean_name(body['data']['displayName'])
        rev = body['rev']
        scheduled = schedules(body['data'])
        values = {":d":json.dumps(body['data'],ensure_ascii=False),
                  ":next":rev+1,":r":rev,":yes":True}
        update = "SET #d=:d, rev=:next"
        if scheduled:
            values.update({":on":"on",":s":scheduled})
            update += ", mailStatus=:on, scheduled=:s"
        else:
            update += " REMOVE mailStatus, scheduled"
        try:
            table.update_item(Key={"name":key},UpdateExpression=update,
                ConditionExpression="rev=:r AND verified=:yes",ExpressionAttributeNames={"#d":"data"},
                ExpressionAttributeValues=values)
        except conflict:
            abort(409)
        return {"rev":rev+1}
    if request.method == 'POST' and action in ('register','login'):
        record_event(row,action)
    return dict(name=row['email'],data=json.loads(row['data']),rev=int(row['rev']))
