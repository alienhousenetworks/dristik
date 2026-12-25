import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import type { UserIdentity } from '@/api/types';
import { claimDevice, clearAccountCache } from '@/lib/session';

export const AUTH_QUERY_KEY = ['auth', 'me'] as const;

export function useAuth() {
  const queryClient = useQueryClient();
  // The cache may still hold the previous account's data (an expired session never signed out).
  const signedIn = (user: UserIdentity) => {
    clearAccountCache(queryClient);
    claimDevice(user);
    queryClient.setQueryData(AUTH_QUERY_KEY, user);
  };

  const meQuery = useQuery({
    queryKey: AUTH_QUERY_KEY,
    queryFn: async () => {
      const res = await api.get<{ user: UserIdentity | null }>('/auth/me');
      return res.user;
    },
    staleTime: 60_000,
    retry: false,
  });

  const loginMutation = useMutation({
    mutationFn: (body: { email: string; password: string }) =>
      api.post<{ user: UserIdentity | null; mfa_required?: boolean; challenge?: string }>('/auth/login', body),
    onSuccess: (data) => {
      // With two-factor on there is no session yet: the page asks for the code next.
      if (data.user) signedIn(data.user);
    },
  });

  const loginMfaMutation = useMutation({
    mutationFn: (body: { challenge: string; code?: string; recovery_code?: string }) =>
      api.post<{ user: UserIdentity }>('/auth/login/2fa', body),
    onSuccess: (data) => signedIn(data.user),
  });

  const signupMutation = useMutation({
    mutationFn: (body: {
      full_name: string;
      email: string;
      password: string;
      organization_name: string;
    }) => api.post<{ user: UserIdentity }>('/auth/signup', body),
    onSuccess: (data) => signedIn(data.user),
  });

  const logoutMutation = useMutation({
    mutationFn: () => api.post<{ ok: boolean }>('/auth/logout'),
    onSuccess: () => {
      queryClient.setQueryData(AUTH_QUERY_KEY, null);
      clearAccountCache(queryClient);
    },
  });

  return {
    user: meQuery.data ?? null,
    isLoading: meQuery.isLoading,
    error: meQuery.error,
    refetch: meQuery.refetch,
    login: loginMutation,
    loginMfa: loginMfaMutation,
    signup: signupMutation,
    logout: logoutMutation,
  };
}
