# Document Gateway

## Rate limits
Error DOC_429 means the client exceeded 120 requests per minute. Wait for the Retry-After header duration before retrying. Subsequent failures require exponential backoff with jitter.

## Escalation
If DOC_429 continues for more than 15 minutes, contact the platform on-call team. Include the request ID and UTC timestamps.
