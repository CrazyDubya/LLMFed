import { createContext, useContext, useState, useEffect, type ReactNode } from 'react';
import { api, ApiError, clearSession, saveSession, SESSION_EXPIRED, SESSION_REFRESHED, type User } from '../api/client';
import { endHotSeat } from '../utils/hotSeat';

type Session =
  | { status: 'signedOut'; token: null }
  | { status: 'checking' | 'unavailable'; token: string }
  | { status: 'signedIn'; token: string; user: User };

interface AuthContextType {
  user: User | null;
  token: string | null;
  login: (username: string, password: string) => Promise<void>;
  register: (email: string, username: string, password: string, signupCode?: string) => Promise<void>;
  /** Both sign this browser in with the new password and every other one out. */
  changePassword: (current: string, next: string) => Promise<void>;
  resetPassword: (code: string, next: string) => Promise<void>;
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

  // The API client renews an expired sign-in by itself; the live feed needs the new token too.
  useEffect(() => {
    const onRefresh = () => {
      const token = localStorage.getItem('token');
      if (token) {
        setSession(current => (current.status !== 'signedOut' && current.token !== token
          ? { ...current, token }
          : current));
      }
    };
    const onExpired = () => {
      endHotSeat();
      clearSession();
      setSession({ status: 'signedOut', token: null });
    };
    window.addEventListener(SESSION_REFRESHED, onRefresh);
    window.addEventListener(SESSION_EXPIRED, onExpired);
    return () => {
      window.removeEventListener(SESSION_REFRESHED, onRefresh);
      window.removeEventListener(SESSION_EXPIRED, onExpired);
    };
  }, []);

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
        clearSession();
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

  const signIn = (reply: { access_token: string; refresh_token?: string; user: User }) => {
    saveSession(reply);
    setSession({ status: 'signedIn', token: reply.access_token, user: reply.user });
  };

  const login = async (username: string, password: string) => {
    signIn(await api.login({ username, password }));
  };

  const register = async (email: string, username: string, password: string, signupCode?: string) => {
    signIn(await api.register({ email, username, password, ...(signupCode && { signup_code: signupCode }) }));
  };

  const changePassword = async (current: string, next: string) => {
    signIn(await api.changePassword({ current_password: current, new_password: next }));
  };

  const resetPassword = async (code: string, next: string) => {
    signIn(await api.resetPassword({ code, new_password: next }));
  };

  const logout = () => {
    endHotSeat();
    clearSession();
    setSession({ status: 'signedOut', token: null });
  };

  const user = session.status === 'signedIn' ? session.user : null;
  return (
    <AuthContext.Provider value={{
      user, token: session.token, login, register, changePassword, resetPassword, logout, sessionStatus: session.status, retrySessionCheck,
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
