import { createContext, useContext, useState, useEffect, type ReactNode } from 'react';
import { api, ApiError, subscribeAuthEvents, type User } from '../api/client';

type Session =
  | { status: 'signedOut'; token: null }
  | { status: 'checking' | 'unavailable'; token: string }
  | { status: 'signedIn'; token: string; user: User };

interface AuthContextType {
  user: User | null;
  token: string | null;
  login: (username: string, password: string) => Promise<void>;
  register: (email: string, username: string, password: string) => Promise<void>;
  logout: () => void;
  sessionStatus: Session['status'];
  retrySessionCheck: () => void;
}

const AuthContext = createContext<AuthContextType | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session>(() => {
    const token = localStorage.getItem('token');
    return token ? { status: 'checking', token } : { status: 'signedOut', token: null };
  });

  useEffect(() => subscribeAuthEvents({
    onTokensRefreshed: ({ access_token }) => {
      setSession(current => {
        if (current.status === 'signedOut' || current.token === access_token) return current;
        return { ...current, token: access_token };
      });
    },
    onAuthFailure: () => {
      localStorage.removeItem('token');
      localStorage.removeItem('refresh_token');
      setSession({ status: 'signedOut', token: null });
    },
  }), []);

  useEffect(() => {
    if (session.status !== 'checking') return;
    const controller = new AbortController();
    api.getMe(controller.signal).then(user => {
      if (!controller.signal.aborted) {
        setSession(current => {
          if (current.status === 'signedOut') return current;
          const activeToken = localStorage.getItem('token') ?? current.token;
          return activeToken
            ? { status: 'signedIn', token: activeToken, user }
            : { status: 'signedOut', token: null };
        });
      }
    }).catch((error: unknown) => {
      if (controller.signal.aborted) return;
      if (error instanceof ApiError && error.status === 401) {
        localStorage.removeItem('token');
        localStorage.removeItem('refresh_token');
        setSession({ status: 'signedOut', token: null });
      } else {
        setSession(current => current.status === 'checking'
          ? { status: 'unavailable', token: current.token }
          : current);
      }
    });
    return () => controller.abort();
  }, [session.status]);

  const retrySessionCheck = () => {
    setSession(current => current.status === 'unavailable'
      ? { status: 'checking', token: current.token }
      : current);
  };

  const signIn = ({
    access_token: token,
    refresh_token: refreshToken,
    user,
  }: { access_token: string; refresh_token?: string; user: User }) => {
    localStorage.setItem('token', token);
    if (refreshToken) {
      localStorage.setItem('refresh_token', refreshToken);
    } else {
      localStorage.removeItem('refresh_token');
    }
    setSession({ status: 'signedIn', token, user });
  };

  const login = async (username: string, password: string) => {
    signIn(await api.login({ username, password }));
  };

  const register = async (email: string, username: string, password: string) => {
    signIn(await api.register({ email, username, password }));
  };

  const logout = () => {
    localStorage.removeItem('token');
    localStorage.removeItem('refresh_token');
    setSession({ status: 'signedOut', token: null });
  };

  const user = session.status === 'signedIn' ? session.user : null;
  return (
    <AuthContext.Provider value={{
      user, token: session.token, login, register, logout, sessionStatus: session.status, retrySessionCheck,
    }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}
