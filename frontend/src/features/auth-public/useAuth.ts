import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import type { UserIdentity } from '@/api/types';

export const AUTH_QUERY_KEY = ['auth', 'me'] as const;

export function useAuth() {
  const queryClient = useQueryClient();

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
      if (data.user) queryClient.setQueryData(AUTH_QUERY_KEY, data.user);
    },
  });

  const loginMfaMutation = useMutation({
    mutationFn: (body: { challenge: string; code?: string; recovery_code?: string }) =>
      api.post<{ user: UserIdentity }>('/auth/login/2fa', body),
    onSuccess: (data) => {
      queryClient.setQueryData(AUTH_QUERY_KEY, data.user);
    },
  });

  const signupMutation = useMutation({
    mutationFn: (body: {
      full_name: string;
      email: string;
      password: string;
      organization_name: string;
    }) => api.post<{ user: UserIdentity }>('/auth/signup', body),
    onSuccess: (data) => {
      queryClient.setQueryData(AUTH_QUERY_KEY, data.user);
    },
  });

  const logoutMutation = useMutation({
    mutationFn: () => api.post<{ ok: boolean }>('/auth/logout'),
    onSuccess: () => {
      queryClient.setQueryData(AUTH_QUERY_KEY, null);
      queryClient.clear();
    },
  });

  return {
    user: meQuery.data ?? null,
    isLoading: meQuery.isLoading,
    error: meQuery.error,
    login: loginMutation,
    loginMfa: loginMfaMutation,
    signup: signupMutation,
    logout: logoutMutation,
  };
}
