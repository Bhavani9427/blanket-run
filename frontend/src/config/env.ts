export interface AppEnvConfig {
  awsRegion: string;
  apiBaseUrl: string;
  cognitoUserPoolId: string;
  cognitoClientId: string;
}

export const envConfig: AppEnvConfig = {
  awsRegion: import.meta.env.VITE_AWS_REGION || "ap-southeast-2",
  apiBaseUrl: import.meta.env.VITE_API_BASE_URL || "http://localhost:3000",
  cognitoUserPoolId: import.meta.env.VITE_COGNITO_USER_POOL_ID || "",
  cognitoClientId: import.meta.env.VITE_COGNITO_USER_POOL_CLIENT_ID || "",
};
