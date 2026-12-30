# CosmoCare Log

CosmoCare Log is a personal cosmetic journal. Users verify their email, create a profile, track products, check off morning, evening and night routines, and export their observations. The journal does not diagnose skin conditions.

## Project files

- `static/` contains the v3.5 homepage, forms, dashboard, illustrations and Lucide icons. See `static/LICENSE` for icon licensing.
- `app.py` and `handler.py` serve the Flask app through an AWS Lambda Function URL.
- `mailer.py` checks for due reminders every minute through EventBridge and sends opted-in emails through Amazon SES.
- `template.yaml` provisions the application, including DynamoDB storage, Cognito email verification and IAM roles.

## Deploy a new AWS stack

1. Install Python 3.12 with pip. From this folder run `python build.py`. On Windows you can use `py build.py`. Lambda supplies boto3.
2. Choose one AWS region. Verify the sender email in SES. In the SES sandbox, verify reminder recipients too.
3. Upload both ZIP files from `dist/` to the root of a private S3 bucket in that region. Keep their filenames unchanged.
4. In CloudFormation choose **Create stack**, upload `template.yaml`, enter the bucket name and verified sender address, review the IAM permissions and submit. AWS charges may apply.
5. After CREATE_COMPLETE open **Outputs → Link**. Check both homepage buttons and Back navigation. Register with a test inbox, add a product and schedule a reminder a few minutes ahead. Leave that step unchecked and check the inbox.

For an existing installation, pushing to GitHub does not update AWS. Avoid creating a second stack if you only want to back up your code.

## Privacy

Keep AWS credentials, environment variables, database exports, journal entries and account details out of Git. Use synthetic observations in demonstrations. The homepage is public. Review access controls and email quotas before sharing the live service widely.
