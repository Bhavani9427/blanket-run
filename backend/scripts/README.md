# Blanket Run Admin & Operations Scripts

## `bootstrap_admin.py`

Out-of-band administrator provisioning script for the Blanket Run Amazon Cognito User Pool in `ap-southeast-2` using the `BlanketRun` AWS CLI profile.

### Security Properties

- Verifies the target Cognito User Pool (`DescribeUserPool`), region prefix (`ap-southeast-2_`), email username attribute policy, and `Admin` group (`GetGroup`) before making any changes.
- Never accepts passwords via CLI flags or environment variables, and never logs passwords, tokens, or secrets.
- Supports Cognito email temporary password delivery (default) or interactive hidden prompt (`--prompt-password`) with `Permanent=False` (`FORCE_CHANGE_PASSWORD`), requiring password rotation on first login.
- Idempotent: safe to re-run without duplicating the user or failing if already assigned to `Admin`.

### Usage (Run Only After Phase 1+ Stack Deploy)

```powershell
cd backend
.\.venv\Scripts\Activate.ps1

# Using stack output UserPoolId (blanket-run-dev) and Cognito email invite:
python scripts/bootstrap_admin.py --email admin@example.org --profile BlanketRun --region ap-southeast-2

# Or interactive temporary password prompt with explicit UserPoolId:
python scripts/bootstrap_admin.py --email admin@example.org --user-pool-id ap-southeast-2_XXXXXXXXX --prompt-password
```
