def lambda_handler(event, context):
    event["response"]["autoConfirmUser"] = True
    event["response"]["autoVerifyEmail"] = True
    event["response"]["autoVerifyPhone"] = False
    return event
