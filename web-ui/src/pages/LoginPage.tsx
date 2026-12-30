import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { getErrorMessage } from '../utils/errors';
import { useLocation, useNavigate } from 'react-router';
import { Field, inputClass } from '../components/ui';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { PageShell } from '../components/ui';

/** Only same-site paths, so a crafted link can't send someone elsewhere after sign-in. */
function returnPath(state: unknown): string {
  const from = (state as { from?: unknown } | null)?.from;
  return typeof from === 'string' && from.startsWith('/') && !from.startsWith('//') && !from.startsWith('/login')
    ? from
    : '/setup';
}

/** The code in a reset link, which sits after the # so it never reaches a server's log. */
function codeInLink(hash: string): string {
  return new URLSearchParams(hash.replace(/^#/, '')).get('reset') ?? '';
}

export default function LoginPage() {
  const { login, register, resetPassword } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [mode, setMode] = useState<'login' | 'register' | 'reset'>(() => (codeInLink(location.hash) ? 'reset' : 'login'));
  const [resetCode, setResetCode] = useState(() => codeInLink(location.hash));
  const isRegister = mode === 'register';
  const isReset = mode === 'reset';
  useDocumentTitle(isReset ? 'Reset password' : isRegister ? 'Register' : 'Sign in');
  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [codeRequired, setCodeRequired] = useState(false);
  const [signupCode, setSignupCode] = useState('');
  const [error, setError] = useState('');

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
      if (isReset) {
        await resetPassword(resetCode, password);
      } else if (isRegister) {
        await register(email, username, password, codeRequired ? signupCode : undefined);
      } else {
        await login(username, password);
      }
      navigate(returnPath(location.state), { replace: true });
    } catch (err) {
      setError(getErrorMessage(err));
    }
  };

  const show = (next: typeof mode) => {
    setMode(next);
    setPassword('');
    setError('');
  };

  return (
    <PageShell mainClassName="min-h-screen flex items-center justify-center">
      <div className="w-full max-w-md p-8">
        <div className="text-center mb-8">
          <h1 className="text-4xl font-bold text-amber-400 mb-2">LLMFed</h1>
          <p className="text-gray-400">Wrestling World Simulator</p>
        </div>

        <div className="bg-panel rounded-lg p-6 border border-gray-800">
          <div role="group" aria-label="Authentication mode" className="flex mb-6">
            <button
              type="button"
              aria-pressed={mode === 'login'}
              onClick={() => show('login')}
              className={`flex-1 py-2 text-center rounded-l ${mode === 'login' ? 'bg-amber-600 text-white' : 'bg-gray-800 text-gray-400'}`}
            >
              Login
            </button>
            <button
              type="button"
              aria-pressed={isRegister}
              onClick={() => show('register')}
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
            {isReset ? (
              <>
                <p className="text-sm text-gray-400">
                  Ask the person who runs this server for a reset code. It works once, for a day.
                </p>
                <Field label="Reset code">
                  <input
                    type="text"
                    placeholder="Reset code"
                    autoComplete="off"
                    value={resetCode}
                    onChange={e => setResetCode(e.target.value)}
                    className={inputClass}
                    required
                  />
                </Field>
              </>
            ) : (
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
            )}
            <Field label={isReset ? 'New password' : 'Password'}>
              <input
                type="password"
                autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                placeholder={isReset ? 'New password, 8 characters or more' : 'Password'}
                minLength={isReset ? 8 : undefined}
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
              {isReset ? 'Save and sign in' : isRegister ? 'Create Account' : 'Sign In'}
            </button>
            {mode === 'login' && (
              <button type="button" onClick={() => show('reset')} className="w-full text-sm text-gray-400 hover:text-gray-200">
                Forgot your password?
              </button>
            )}
          </form>
        </div>
      </div>
    </PageShell>
  );
}
