/**
 * Project-aware drop-ins for react-router's Link, NavLink, Navigate and useNavigate.
 *
 * Code keeps writing logical paths (`<Link to="/audits/new">`); these resolve them to the active
 * project's URL (`/p/prj_x/audits/new`). Workspace paths, relative paths and external URLs pass
 * through unchanged.
 */
import { forwardRef, useCallback } from 'react';
import {
  Link as RouterLink,
  Navigate as RouterNavigate,
  NavLink as RouterNavLink,
  useLocation,
  useNavigate as useRouterNavigate,
  type LinkProps,
  type NavigateOptions,
  type NavigateProps,
  type NavLinkProps,
  type To,
} from 'react-router-dom';
import { toLogicalPath, toProjectPath } from '@/app/projectScope';
import { useActiveProjectId } from '@/stores/projectSelection';

function scopeTo(to: To, projectId: string | null): To {
  if (typeof to === 'string') return toProjectPath(to, projectId);
  if (to.pathname) return { ...to, pathname: toProjectPath(to.pathname, projectId) };
  return to;
}

/** Resolves logical paths for the active project. */
export function useProjectPath(): (to: string) => string {
  const projectId = useActiveProjectId();
  return useCallback((to: string) => toProjectPath(to, projectId), [projectId]);
}

export const Link = forwardRef<HTMLAnchorElement, LinkProps>(function ProjectLink({ to, ...rest }, ref) {
  const projectId = useActiveProjectId();
  return <RouterLink ref={ref} to={scopeTo(to, projectId)} {...rest} />;
});

export const NavLink = forwardRef<HTMLAnchorElement, NavLinkProps>(function ProjectNavLink({ to, ...rest }, ref) {
  const projectId = useActiveProjectId();
  return <RouterNavLink ref={ref} to={scopeTo(to, projectId)} {...rest} />;
});

export function Navigate({ to, ...rest }: NavigateProps) {
  const projectId = useActiveProjectId();
  return <RouterNavigate to={scopeTo(to, projectId)} {...rest} />;
}

type NavigateFn = {
  (to: To, options?: NavigateOptions): void;
  (delta: number): void;
};

export function useNavigate(): NavigateFn {
  const navigate = useRouterNavigate();
  const projectId = useActiveProjectId();
  return useCallback(
    ((to: To | number, options?: NavigateOptions) => {
      if (typeof to === 'number') {
        navigate(to);
        return;
      }
      navigate(scopeTo(to, projectId), options);
    }) as NavigateFn,
    [navigate, projectId],
  );
}

/**
 * The current location with the project prefix removed: `/p/prj_x/seo/keywords` -> `/seo/keywords`.
 * Use this, not `useLocation()`, for logic that matches on the path (section tabs, active state).
 */
export function useLogicalLocation() {
  const location = useLocation();
  return { ...location, pathname: toLogicalPath(location.pathname) };
}
