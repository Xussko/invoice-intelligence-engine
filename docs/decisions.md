# Decisions

## Python and offline operation

Use the same Python 3.12 runtime family on workstations and [Lambda](https://docs.aws.amazon.com/lambda/latest/dg/lambda-python.html). A locked uv project avoids drift between contributors. The infra group isolates CDK and cloud emulators from runtime dependencies. Default tests block network access to prevent accidental paid calls.
