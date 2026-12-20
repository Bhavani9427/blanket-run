import { AuthProvider } from "./auth/AuthContext";
import { configureAmplifyAuth } from "./auth/amplifyConfig";
import { LandingPage } from "./pages/LandingPage";

const authConfigured = configureAmplifyAuth();

export function App() {
  return (
    <AuthProvider authConfigured={authConfigured}>
      <LandingPage />
    </AuthProvider>
  );
}

export default App;
