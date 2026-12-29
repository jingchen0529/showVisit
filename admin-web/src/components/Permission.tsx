import type { ReactNode } from 'react';
import { useAuthStore } from '@/stores/authStore';

export function usePermission(code?: string | string[]): boolean {
  return useAuthStore((s) => s.hasPermission(code));
}

export function Permission({
  code,
  fallback = null,
  children,
}: {
  code: string | string[];
  fallback?: ReactNode;
  children: ReactNode;
}) {
  const allowed = usePermission(code);
  return allowed ? <>{children}</> : <>{fallback}</>;
}
