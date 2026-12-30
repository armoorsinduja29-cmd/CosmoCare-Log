"""EventBridge runs this function once per minute. No browser is required."""
import os
import time
import hashlib
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import boto3
from botocore.exceptions import ClientError

profiles = boto3.resource('dynamodb').Table(os.environ['TABLE'])
ses = boto3.client('ses')


def due(product, now):
    local = now.astimezone(ZoneInfo(product['zone']))
    hour, minute = map(int, product['time'].split(':'))
    elapsed = local.hour * 60 + local.minute - hour * 60 - minute
    if 0 <= elapsed < 5:
        return local.date().isoformat()


def deliver(key, product, day):
    token = hashlib.sha256(repr((key, product['id'], day, product['slot'])).encode()).hexdigest()
    marker = {'name': 'delivery:' + token}
    try:
        profiles.put_item(Item={**marker, 'expiresAt': int(time.time())+259200},
                          ConditionExpression='attribute_not_exists(#k)',
                          ExpressionAttributeNames={'#k':'name'})
    except profiles.meta.client.exceptions.ConditionalCheckFailedException:
        return False
    body = (f"{product['title']} is still unchecked in your {product['slot'].lower()} routine. "
            "If you already used it, mark it complete in CosmoCare Log.\n\n"
            f"Open your routine at {os.environ['SITE']}\n"
            "To stop these emails, open Products, select the reminder and choose Turn off email.")
    try:
        ses.send_email(Source=os.environ['SENDER'], Destination={'ToAddresses':[product['recipient']]},
            Message={'Subject':{'Data':'CosmoCare routine reminder'},
                     'Body':{'Text':{'Data':body,'Charset':'UTF-8'}}})
    except ClientError:
        profiles.delete_item(Key=marker)
        raise
    return True


def run(now):
    args = dict(IndexName='EmailSchedules',KeyConditionExpression='mailStatus = :on',
                ExpressionAttributeValues={':on':'on'})
    sent = errors = 0
    while True:
        page = profiles.query(**args)
        for user in page['Items']:
            if not any(due(p,now) for p in user.get('scheduled',[])):
                continue
            # Read current state to catch completed, removed or rescheduled steps.
            row = profiles.get_item(Key={'name':user['name']},ConsistentRead=True,
                ProjectionExpression='scheduled, verified, email').get('Item',{})
            if row.get('verified') is not True:
                continue
            for p in row.get('scheduled',[]):
                day = due(p,now)
                if not day or p.get('completed') == day:
                    continue
                try:
                    sent += deliver(user['name'],dict(p,recipient=row['email']),day)
                except ClientError as exc:
                    print('Reminder failure', diagnostic(exc))
                    errors += 1
        if 'LastEvaluatedKey' not in page:
            break
        args['ExclusiveStartKey'] = page['LastEvaluatedKey']
    if errors:
        raise RuntimeError('One or more reminders failed')
    return sent


def diagnostic(exc):
    error = exc.response['Error']
    message = error.get('Message','').lower()
    reasons = ['explicit deny', 'permissions boundary', 'service control policy',
               'no identity-based policy', 'not verified', 'sending paused']
    return dict(operation=exc.operation_name, code=error['Code'],
                reason=next((r for r in reasons if r in message), 'Check permissions and SES status'),
                requestId=exc.response.get('ResponseMetadata',{}).get('RequestId'))


def handler(event,context):
    if event == {'testSender': True}:
        sender = os.environ['SENDER']
        try:
            ses.send_email(Source=sender, Destination={'ToAddresses':[sender]},
                Message={'Subject':{'Data':'CosmoCare email test'},
                         'Body':{'Text':{'Data':'Your CosmoCare sender test reached this inbox.'}}})
            return {'result':'Accepted by SES'}
        except ClientError as exc:
            return diagnostic(exc)
    return run(datetime.now(timezone.utc))
