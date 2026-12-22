import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { AlertTriangle, Layers, Search, UserPlus, Users, X } from "../components/ui/icons";
import { clsx } from "../components/ui/clsx";
import { Layout } from "../components/shared/Layout";
import { WorkspaceCommandBar } from "../components/shared/WorkspaceCommandBar";
import { useAuthStore } from "../store/authStore";
import {
  usersAPI,
  type ManagedOrganization,
  type ManagedUser,
  type ManagedUserRole,
} from "../services/api";

const ROLE_OPTIONS: { value: ManagedUserRole; label: string }[] = [
  { value: "financial_user", label: "Financial user" },
  { value: "auditor", label: "Auditor" },
  { value: "admin", label: "Administrator" },
  { value: "platform_admin", label: "Platform administrator" },
];

const emptyForm = {
  email: "",
  first_name: "",
  last_name: "",
  role: "financial_user" as ManagedUserRole,
  organization_id: "",
};

function canManageUsers(role?: string | null) {
  return role === "platform_admin" || role === "admin";
}

function roleLabel(role: string) {
  return ROLE_OPTIONS.find((r) => r.value === role)?.label || role;
}

export default function UsersPage() {
  const navigate = useNavigate();
  const { user, logout } = useAuthStore();
  const isPlatformAdmin = user?.role === "platform_admin";

  const [users, setUsers] = useState<ManagedUser[]>([]);
  const [orgs, setOrgs] = useState<ManagedOrganization[]>([]);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [updatingId, setUpdatingId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState(emptyForm);

  useEffect(() => {
    if (!canManageUsers(user?.role)) {
      navigate("/launcher", { replace: true });
    }
  }, [user?.role, navigate]);

  const load = async (q = query) => {
    setLoading(true);
    setError("");
    try {
      const [{ data: userData }, orgResp] = await Promise.all([
        usersAPI.list(q.trim() || undefined),
        usersAPI.organizations(),
      ]);
      setUsers(userData.results || []);
      const nextOrgs = orgResp.data || [];
      setOrgs(nextOrgs);
      if (!isPlatformAdmin && nextOrgs.length === 1) {
        setForm((f) => (f.organization_id ? f : { ...f, organization_id: nextOrgs[0].id }));
      }
    } catch (err: any) {
      if (err.response?.status === 401) {
        logout();
        navigate("/login");
        return;
      }
      setError(err.response?.data?.detail || "Failed to load users");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (canManageUsers(user?.role)) {
      void load();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.role]);

  const roleChoices = useMemo(
    () => (isPlatformAdmin ? ROLE_OPTIONS : ROLE_OPTIONS.filter((r) => r.value !== "platform_admin")),
    [isPlatformAdmin],
  );

  const handleCreate = async (event: FormEvent) => {
    event.preventDefault();
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const { data } = await usersAPI.create({
        email: form.email.trim(),
        first_name: form.first_name.trim(),
        last_name: form.last_name.trim(),
        role: form.role || "financial_user",
        organization_id: form.organization_id || null,
      });
      if (data.temporary_password) {
        setNotice(
          (data.warning ? `${data.warning} ` : "")
            + `Temporary password for ${data.email}: ${data.temporary_password} `
            + "(shown once — they must change it on first Keycloak sign-in). "
            + "Or they can use Continue with Microsoft if that mailbox is linked.",
        );
      } else if (data.invitation_sent) {
        setNotice(
          data.detail
            || `Provisioned ${data.email}. A set-password email was sent via Keycloak. `
              + "They can also use Continue with Microsoft if that account matches this email.",
        );
      } else {
        setNotice(
          data.warning
            || data.detail
            || `Provisioned ${data.email} as ${roleLabel(data.role)}.`,
        );
      }
      setForm({
        ...emptyForm,
        organization_id: !isPlatformAdmin && orgs.length === 1 ? orgs[0].id : "",
      });
      setShowForm(false);
      await load();
    } catch (err: any) {
      setError(err.response?.data?.detail || "Failed to create user");
    } finally {
      setSaving(false);
    }
  };

  const patchUser = async (target: ManagedUser, payload: Parameters<typeof usersAPI.update>[1]) => {
    setUpdatingId(target.id);
    setError("");
    setNotice("");
    try {
      const { data } = await usersAPI.update(target.id, payload);
      setUsers((prev) => prev.map((u) => (u.id === data.id ? data : u)));
      if (data.warning) {
        setNotice(data.warning);
      } else if (payload.role && payload.role !== target.role) {
        setNotice(`${data.email} is now ${roleLabel(data.role)}.`);
      } else if (typeof payload.is_active === "boolean") {
        setNotice(`${data.email} is now ${data.is_active ? "active" : "inactive"}.`);
      } else if ("organization_id" in payload) {
        setNotice(`Organization updated for ${data.email}.`);
      }
    } catch (err: any) {
      setError(err.response?.data?.detail || "Failed to update user");
      await load();
    } finally {
      setUpdatingId(null);
    }
  };

  return (
    <Layout
      sidebarTitle="HUB ADMIN"
      sidebarSubtitle="Identity & access"
      sidebar={() => (
        <div className="space-y-1 px-2 py-2">
          <Link
            to="/launcher"
            className="flex w-full items-center gap-2.5 border-l-4 border-transparent px-2.5 py-2 text-left text-[#1F2933] transition-colors hover:bg-[#E8EAEC]"
          >
            <Layers className="h-4 w-4" />
            <span className="text-sm font-medium">Systems launcher</span>
          </Link>
          <div className="flex w-full items-center gap-2.5 border-l-4 border-[#287EAD] bg-[#C5E6F5] px-2.5 py-2 text-[#0B3B60]">
            <Users className="h-4 w-4" />
            <span className="text-sm font-semibold">Users</span>
          </div>
        </div>
      )}
    >
      <WorkspaceCommandBar>
        <div className="flex items-center gap-2 text-white">
          <Users className="h-4 w-4 text-white/80" />
          <span className="text-xs font-semibold uppercase tracking-wider text-white/80">
            Operations Workspace
          </span>
          <span className="text-white/40">/</span>
          <span className="text-sm font-semibold tracking-wide text-white">User management</span>
        </div>
      </WorkspaceCommandBar>

      <div className="mx-auto max-w-6xl space-y-6">
        <div className="flex flex-col justify-between gap-4 border-b border-[#C8CDD2] pb-5 md:flex-row md:items-end">
          <div>
            <span className="text-[11px] font-bold uppercase tracking-wider text-[#287EAD]">
              ACCESS CONTROL
            </span>
            <h2 className="text-2xl font-bold tracking-tight text-[#182332]">Hub users</h2>
            <p className="mt-1 max-w-2xl text-sm text-slate-600">
              This directory is the source of truth for roles and org access.
              Keycloak only handles sign-in identity — ignore Keycloak&apos;s built-in
              account/realm roles. New users default to <strong>Financial user</strong>;
              platform admins elevate to Administrator or Platform administrator here.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setShowForm((v) => !v)}
            className="inline-flex items-center gap-2 bg-[#287EAD] px-3.5 py-2 text-sm font-semibold text-white transition hover:bg-[#1f6a92]"
          >
            <UserPlus className="h-4 w-4" />
            Add user
          </button>
        </div>

        {(error || notice) && (
          <div
            className={clsx(
              "flex items-start gap-2 border px-3 py-2.5 text-sm",
              error
                ? "border-red-200 bg-red-50 text-red-800"
                : "border-emerald-200 bg-emerald-50 text-emerald-800",
            )}
          >
            {error ? <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /> : null}
            <span className="flex-1">{error || notice}</span>
            <button type="button" onClick={() => { setError(""); setNotice(""); }} aria-label="Dismiss">
              <X className="h-4 w-4" />
            </button>
          </div>
        )}

        {showForm && (
          <form
            onSubmit={handleCreate}
            className="space-y-4 border border-[#C8CDD2] bg-white p-4 shadow-sm"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-[#182332]">Provision user</h3>
              <button type="button" onClick={() => setShowForm(false)} aria-label="Close form">
                <X className="h-4 w-4 text-slate-500" />
              </button>
            </div>
            <div className="grid gap-3 md:grid-cols-2">
              <label className="block text-sm">
                <span className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-500">Email</span>
                <input
                  required
                  type="email"
                  value={form.email}
                  onChange={(e) => setForm((f) => ({ ...f, email: e.target.value }))}
                  placeholder="user@example.com"
                  className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
                />
              </label>
              <label className="block text-sm">
                <span className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-500">Role</span>
                <select
                  value={form.role}
                  onChange={(e) => setForm((f) => ({ ...f, role: e.target.value as ManagedUserRole }))}
                  className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
                >
                  {roleChoices.map((opt) => (
                    <option key={opt.value} value={opt.value}>{opt.label}</option>
                  ))}
                </select>
              </label>
              <label className="block text-sm">
                <span className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-500">First name</span>
                <input
                  required
                  value={form.first_name}
                  onChange={(e) => setForm((f) => ({ ...f, first_name: e.target.value }))}
                  className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
                />
              </label>
              <label className="block text-sm">
                <span className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-500">Last name</span>
                <input
                  required
                  value={form.last_name}
                  onChange={(e) => setForm((f) => ({ ...f, last_name: e.target.value }))}
                  className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
                />
              </label>
              <label className="block text-sm md:col-span-2">
                <span className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-500">Organization</span>
                <select
                  value={form.organization_id}
                  onChange={(e) => setForm((f) => ({ ...f, organization_id: e.target.value }))}
                  disabled={!isPlatformAdmin && orgs.length === 1}
                  className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-50"
                >
                  {isPlatformAdmin && <option value="">No organization</option>}
                  {orgs.map((org) => (
                    <option key={org.id} value={org.id}>{org.name} ({org.code})</option>
                  ))}
                </select>
              </label>
            </div>
            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowForm(false)}
                className="border border-[#C8CDD2] bg-white px-3.5 py-2 text-sm font-medium text-slate-700"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={saving}
                className="bg-[#287EAD] px-3.5 py-2 text-sm font-semibold text-white disabled:opacity-60"
              >
                {saving ? "Saving…" : "Create & sync to Keycloak"}
              </button>
            </div>
          </form>
        )}

        <div className="flex items-center gap-2 border border-[#C8CDD2] bg-white px-3 py-2">
          <Search className="h-4 w-4 text-slate-400" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") void load(query);
            }}
            placeholder="Search by email or name"
            className="min-w-0 flex-1 border-0 bg-transparent text-sm outline-none"
          />
          <button
            type="button"
            onClick={() => void load(query)}
            className="text-xs font-semibold uppercase tracking-wide text-[#287EAD]"
          >
            Search
          </button>
        </div>

        <div className="overflow-x-auto border border-[#C8CDD2] bg-white">
          <table className="min-w-full text-left text-sm">
            <thead className="border-b border-[#C8CDD2] bg-[#F6F7F8] text-[11px] uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-3 py-2.5 font-semibold">User</th>
                <th className="px-3 py-2.5 font-semibold">Role</th>
                <th className="px-3 py-2.5 font-semibold">Organization</th>
                <th className="px-3 py-2.5 font-semibold">Status</th>
                <th className="px-3 py-2.5 font-semibold">Keycloak</th>
                <th className="px-3 py-2.5 font-semibold">Actions</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr>
                  <td colSpan={6} className="px-3 py-8 text-center text-slate-500">Loading users…</td>
                </tr>
              ) : users.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-3 py-8 text-center text-slate-500">No users found.</td>
                </tr>
              ) : (
                users.map((row) => {
                  const isSelf = row.id === user?.id;
                  const busy = updatingId === row.id;
                  const rowRoleChoices =
                    isPlatformAdmin
                      ? ROLE_OPTIONS
                      : ROLE_OPTIONS.filter((r) => r.value !== "platform_admin");
                  return (
                    <tr key={row.id} className="border-b border-[#E8EAEC] last:border-0">
                      <td className="px-3 py-3">
                        <div className="font-medium text-[#182332]">{row.email}</div>
                        <div className="text-xs text-slate-500">
                          {row.first_name} {row.last_name}
                        </div>
                      </td>
                      <td className="px-3 py-3">
                        <select
                          value={row.role}
                          disabled={busy || isSelf}
                          title={isSelf ? "You cannot change your own role" : undefined}
                          onChange={(e) => {
                            const next = e.target.value as ManagedUserRole;
                            if (next === row.role) return;
                            void patchUser(row, { role: next });
                          }}
                          className="max-w-[11rem] border border-[#C8CDD2] bg-white px-2 py-1.5 text-sm outline-none focus:border-[#287EAD] disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-slate-500"
                        >
                          {/* Keep current value visible even if not in choices (e.g. viewing platform_admin as org admin) */}
                          {!rowRoleChoices.some((r) => r.value === row.role) && (
                            <option value={row.role}>{roleLabel(row.role)}</option>
                          )}
                          {rowRoleChoices.map((opt) => (
                            <option key={opt.value} value={opt.value}>{opt.label}</option>
                          ))}
                        </select>
                      </td>
                      <td className="px-3 py-3">
                        {isPlatformAdmin ? (
                          <select
                            value={row.organization_id || ""}
                            disabled={busy}
                            onChange={(e) => {
                              const next = e.target.value || null;
                              if (next === (row.organization_id || null)) return;
                              void patchUser(row, { organization_id: next });
                            }}
                            className="max-w-[12rem] border border-[#C8CDD2] bg-white px-2 py-1.5 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-50"
                          >
                            <option value="">No organization</option>
                            {orgs.map((org) => (
                              <option key={org.id} value={org.id}>{org.name}</option>
                            ))}
                          </select>
                        ) : (
                          <span className="text-slate-700">{row.organization_name || "—"}</span>
                        )}
                      </td>
                      <td className="px-3 py-3">
                        <span
                          className={clsx(
                            "inline-flex border px-2 py-0.5 text-[11px] font-semibold uppercase",
                            row.is_active
                              ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                              : "border-slate-200 bg-slate-100 text-slate-600",
                          )}
                        >
                          {row.is_active ? "Active" : "Inactive"}
                        </span>
                      </td>
                      <td className="px-3 py-3 font-mono text-[11px] text-slate-500">
                        {row.keycloak_id ? `${row.keycloak_id.slice(0, 8)}…` : "not linked"}
                      </td>
                      <td className="px-3 py-3">
                        <button
                          type="button"
                          disabled={busy || isSelf}
                          onClick={() => void patchUser(row, { is_active: !row.is_active })}
                          className="text-xs font-semibold text-[#287EAD] disabled:cursor-not-allowed disabled:text-slate-400"
                        >
                          {row.is_active ? "Deactivate" : "Activate"}
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </Layout>
  );
}
