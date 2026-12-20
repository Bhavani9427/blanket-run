import { Amplify } from "aws-amplify";
import { envConfig } from "../config/env";

/**
 * Configures Amplify Auth against the SAM-managed Cognito User Pool in ap-southeast-2.
 * Phase 1 will wire interactive sign-in/sign-up flows (PKCE, no client secret).
 */
export function configureAmplifyAuth(): boolean {
  if (!envConfig.cognitoUserPoolId || !envConfig.cognitoClientId) {
    return false;
  }

  Amplify.configure({
    Auth: {
      Cognito: {
        userPoolId: envConfig.cognitoUserPoolId,
        userPoolClientId: envConfig.cognitoClientId,
        loginWith: {
          email: true,
        },
      },
    },
  });

  return true;
}
