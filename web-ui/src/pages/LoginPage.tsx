import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { getErrorMessage } from '../utils/errors';
import { useLocation, useNavigate } from 'react-router-dom';
import { Field, inputClass } from '../components/ui';

/** Only same-site paths, so a crafted link can't send someone elsewhere after sign-in. */
function returnPath(state: unknown): string {
  const from = (state as { from?: unknown } | null)?.from;
  return typeof from === 'string' && from.startsWith('/') && !from.startsWith('//') && !from.startsWith('/login')
    ? from
    : '/setup';
}

export default function LoginPage() {
  const { login, register } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [isRegister, setIsRegister] = useState(false);
  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [codeRequired, setCodeRequired] = useState(false);
  const [signupCode, setSignupCode] = useState('');
  const [error, setError] = useState('');

  const switchMode = (registerMode: boolean) => {
    setIsRegister(registerMode);
    setError('');
  };

  useEffect(() => {
    if (!isRegister) return;
    const controller = new AbortController();
    // If this can't be read, the server still says so when a code is missing.
    api.getSignupRules(controller.signal).then(rules => setCodeRequired(rules.code_required), () => {});
    return () => controller.abort();
  }, [isRegister]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    try {
      if (isRegister) {
        await register(email, username, password, codeRequired ? signupCode : undefined);
      } else {
        await login(username, password);
      }
      navigate(returnPath(location.state), { replace: true });
    } catch (err) {
      setError(getErrorMessage(err));
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-surface">
      <div className="w-full max-w-md p-8">
        <div className="text-center mb-8">
          <h1 className="text-4xl font-bold text-amber-400 mb-2">LLMFed</h1>
          <p className="text-gray-400">Wrestling World Simulator</p>
        </div>

        <div className="bg-panel rounded-lg p-6 border border-gray-800">
          <div role="group" aria-label="Authentication mode" className="flex mb-6">
            <button
              type="button"
              aria-pressed={!isRegister}
              onClick={() => switchMode(false)}
              className={`flex-1 py-2 text-center rounded-l ${!isRegister ? 'bg-amber-600 text-white' : 'bg-gray-800 text-gray-400'}`}
            >
              Login
            </button>
            <button
              type="button"
              aria-pressed={isRegister}
              onClick={() => switchMode(true)}
              className={`flex-1 py-2 text-center rounded-r ${isRegister ? 'bg-amber-600 text-white' : 'bg-gray-800 text-gray-400'}`}
            >
              Register
            </button>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            {isRegister && (
              <Field label="Email">
                <input
                  type="email"
                  autoComplete="email"
                  placeholder="Email"
                  value={email}
                  onChange={e => setEmail(e.target.value)}
                  className={inputClass}
                  required
                />
              </Field>
            )}
            <Field label="Username">
              <input
                type="text"
                autoComplete="username"
                placeholder="Username"
                value={username}
                onChange={e => setUsername(e.target.value)}
                className={inputClass}
                required
              />
            </Field>
            <Field label="Password">
              <input
                type="password"
                autoComplete={isRegister ? 'new-password' : 'current-password'}
                placeholder="Password"
                value={password}
                onChange={e => setPassword(e.target.value)}
                className={inputClass}
                required
              />
            </Field>
            {isRegister && codeRequired && (
              <Field label="Sign-up code">
                <input
                  type="text"
                  placeholder="Sign-up code from the host"
                  autoComplete="off"
                  value={signupCode}
                  onChange={e => setSignupCode(e.target.value)}
                  className={inputClass}
                  required
                />
              </Field>
            )}
            {error && <p role="alert" className="text-red-400 text-sm">{error}</p>}
            <button
              type="submit"
              className="w-full py-3 bg-amber-600 hover:bg-amber-500 text-white font-semibold rounded transition-colors"
            >
              {isRegister ? 'Create Account' : 'Sign In'}
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
