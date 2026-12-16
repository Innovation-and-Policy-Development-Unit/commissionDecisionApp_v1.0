/**
 * SCDMS Administration — Roles & Permissions hub
 *
 * Tabs: Users | Roles | Permissions
 * (API Keys, System Config, Security, and Backup & Restore use separate sidebar routes.)
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import BackupGroupPicker, { effectiveGroups } from '../../components/admin/BackupGroupPicker'
import SharedModal from '../../components/shared/Modal'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  AlertCircle,
  AlertTriangle,
  Archive,
  Calendar,
  Check,
  CheckCircle2,
  ChevronRight,
  Clock,
  Cloud,
  UploadCloud,
  Download,
  Edit2,
  Fingerprint,
  HardDrive,
  KeyRound,
  KeySquare,
  Lock,
  Mail,
  MoreVertical,
  Plus,
  RefreshCw,
  Search,
  Settings,
  Shield,
  ShieldAlert,
  Sparkles,
  ToggleLeft,
  ToggleRight,
  Trash2,
  Upload,
  UserCheck,
  UserX,
  Users,
  X,
} from 'lucide-react'
import api from '../../api/client'
import { fetchAllPaginated } from '../../utils/paginatedApi'
import { useAuth } from '../../context/AuthContext'
import { useTheme } from '../../context/ThemeContext'
import { useToast } from '../../context/ToastContext'
import { useConfirm } from '../../context/ConfirmContext'
import {
  userCanAccessAdminPanel, userCanManageRoles, userCanManageUsers,
} from '../../utils/adminAccess'
import { attachDialog } from '../../utils/dialogFocus'

const TABS = [
  { id: 'users',       label: 'Users',            icon: Users,       needs: 'users'  },
  { id: 'roles',       label: 'Roles',            icon: Shield,      needs: 'roles'  },
  { id: 'permissions', label: 'Permissions',      icon: KeyRound,    needs: 'roles'  },
]

const ROLE_CHOICES = [
  { value: 'psc_admin', label: 'PSC Administrator' },
  { value: 'receptionist', label: 'Receptionist' },
  { value: 'psc_officer', label: 'PSC Officer' },
  { value: 'psc_secretary', label: 'PSC Secretary' },
  { value: 'deputy_secretary', label: 'Deputy Secretary' },
  { value: 'senior_admin_officer', label: 'Senior Administration Officer' },
  { value: 'psc_commissioner', label: 'PSC Commissioner' },
  { value: 'chairperson', label: 'Chairman' },
  { value: 'psc_manager', label: 'OPSC Manager (post-decision)' },
  { value: 'principal_officer', label: 'Principal Officer (post-decision)' },
  { value: 'senior_officer', label: 'Senior Officer' },
  { value: 'vipam_manager', label: 'VIPAM Manager' },
  { value: 'hr_unit_manager', label: 'HR Unit Manager' },
  { value: 'odu_manager', label: 'ODU Manager' },
  { value: 'csu_manager', label: 'CSU Manager' },
  { value: 'compliance_manager', label: 'Compliance Manager' },
  { value: 'compliance_senior', label: 'Compliance Senior Officer' },
  { value: 'vipam_principal', label: 'VIPAM Principal' },
  { value: 'hr_unit_principal', label: 'HR Unit Principal' },
  { value: 'odu_principal', label: 'ODU Principal' },
  { value: 'compliance_principal', label: 'Compliance Principal' },
  { value: 'vipam_senior', label: 'VIPAM Senior Officer' },
  { value: 'hr_unit_senior', label: 'HR Unit Senior Officer' },
  { value: 'odu_senior', label: 'ODU Senior Officer' },
  { value: 'csu_senior', label: 'CSU Senior Officer' },
  { value: 'secretary_opsc', label: 'Secretary, OPSC' },
  { value: 'dg_director', label: 'DG / Director (Ministry Read-Only)' },
  { value: 'commission_member', label: 'Commission Member' },
  { value: 'panel_member', label: 'Investigation Panel Member' },
  { value: 'ministry_hr', label: 'Ministry HR Officer' },
  { value: 'dept_admin', label: 'Department Admin Officer' },
  { value: 'head_of_agency', label: 'Head of Agency' },
  { value: 'traveller', label: 'Public Servant (Travel)' },
  { value: 'hrmis_reviewer', label: 'Manager HRMIS (Read-Only Reviewer)' },
]

const PERM_CATEGORIES = [
  { value: 'submissions', label: 'Submissions' },
  { value: 'workflow', label: 'Workflow & Transitions' },
  { value: 'reports', label: 'Reports & Analytics' },
  { value: 'secretariat', label: 'Secretariat Functions' },
  { value: 'tasks', label: 'Task Allocation' },
  { value: 'administration', label: 'System Administration' },
]

const ROLE_COLORS = {
  psc_admin: 'bg-violet-100 text-violet-700 dark:bg-violet-900/30 dark:text-violet-300',
  psc_officer: 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300',
  psc_secretary: 'bg-cyan-100 text-cyan-700 dark:bg-cyan-900/30 dark:text-cyan-300',
  deputy_secretary: 'bg-sky-100 text-sky-700 dark:bg-sky-900/30 dark:text-sky-300',
  psc_commissioner: 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300',
  psc_manager: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300',
  principal_officer: 'bg-teal-100 text-teal-700 dark:bg-teal-900/30 dark:text-teal-300',
  senior_officer: 'bg-sky-100 text-sky-700 dark:bg-sky-900/30 dark:text-sky-300',
  ministry_hr: 'bg-orange-100 text-orange-700 dark:bg-orange-900/30 dark:text-orange-300',
  dept_admin: 'bg-pink-100 text-pink-700 dark:bg-pink-900/30 dark:text-pink-300',
  compliance_manager:  'bg-rose-100 text-rose-700 dark:bg-rose-900/30 dark:text-rose-300',
  compliance_senior:   'bg-fuchsia-100 text-fuchsia-700 dark:bg-fuchsia-900/30 dark:text-fuchsia-300',
  compliance_principal:'bg-rose-100 text-rose-800 dark:bg-rose-900/30 dark:text-rose-300',
  secretary_opsc:      'bg-indigo-100 text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-300',
  dg_director:         'bg-slate-100 text-slate-700 dark:bg-slate-700/40 dark:text-slate-300',
  commission_member:   'bg-amber-100 text-amber-800 dark:bg-amber-900/30 dark:text-amber-300',
  panel_member:        'bg-teal-100 text-teal-700 dark:bg-teal-900/30 dark:text-teal-300',
  hrmis_reviewer:      'bg-slate-100 text-slate-700 dark:bg-slate-700/40 dark:text-slate-300',
}

const CAT_COLORS = {
  submissions: 'bg-blue-50 text-blue-700 dark:bg-blue-900/20 dark:text-blue-300',
  workflow: 'bg-violet-50 text-violet-700 dark:bg-violet-900/20 dark:text-violet-300',
  reports: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-900/20 dark:text-emerald-300',
  secretariat: 'bg-amber-50 text-amber-700 dark:bg-amber-900/20 dark:text-amber-300',
  tasks: 'bg-teal-50 text-teal-700 dark:bg-teal-900/20 dark:text-teal-300',
  administration: 'bg-red-50 text-red-700 dark:bg-red-900/20 dark:text-red-300',
}

function RoleBadge({ role }) {
  const label = ROLE_CHOICES.find(r => r.value === role)?.label ?? role
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded-md text-xs font-medium ${ROLE_COLORS[role] ?? 'bg-slate-100 text-slate-600'}`}
    >
      {label}
    </span>
  )
}

function CatBadge({ cat }) {
  const label = PERM_CATEGORIES.find(c => c.value === cat)?.label ?? cat
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded-md text-xs font-medium ${CAT_COLORS[cat] ?? 'bg-slate-100 text-slate-600'}`}
    >
      {label}
    </span>
  )
}

function Modal({ title, onClose, children, wide }) {
  return (
    <SharedModal open onClose={onClose} title={title} size={wide ? 'lg' : 'md'}>
      {children}
    </SharedModal>
  )
}

function ErrorBanner({ error }) {
  if (!error) return null
  return (
    <div className="flex items-start gap-2 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900/40 dark:bg-red-900/20 dark:text-red-300 mb-4">
      <AlertCircle size={14} className="mt-0.5 flex-shrink-0" />
      {error}
    </div>
  )
}

function SuccessBanner({ message, onClear }) {
  if (!message) return null
  return (
    <div className="flex items-center justify-between gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700 mb-4 animate-in fade-in slide-in-from-top-2">
      <div className="flex items-center gap-2">
        <Check size={16} />
        {message}
      </div>
      <button onClick={onClear}><X size={14} /></button>
    </div>
  )
}

const EMPTY_USER_FORM = {
  username: '',
  email: '',
  password: '',
  first_name: '',
  last_name: '',
  role: 'psc_officer',
  ministry_id: '',
  department_id: '',
  unit_id: '',
}

function UsersTab({ users, ministries, departments, units, onRefresh }) {
  const toast = useToast()
  const confirm = useConfirm()
  const { user: currentUser } = useAuth()
  const isSuperuser = Boolean(currentUser?.is_superuser)
  const [search, setSearch] = useState('')
  const [roleFilter, setRoleFilter] = useState('')
  const [modal, setModal] = useState(null)
  const [target, setTarget] = useState(null)
  const [form, setForm] = useState(EMPTY_USER_FORM)
  const [pwForm, setPwForm] = useState({ password: '' })
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [selected, setSelected] = useState(new Set())
  const [deptOptions, setDeptOptions] = useState([])
  const [unitOptions, setUnitOptions] = useState([])
  const [loadingDepts, setLoadingDepts] = useState(false)

  const filtered = users.filter(u => {
    const q = search.toLowerCase()
    const matchQ = !q || u.username.toLowerCase().includes(q) || (u.email || '').toLowerCase().includes(q)
    const matchR = !roleFilter || u.role === roleFilter
    return matchQ && matchR
  })

  const toggleAll = () => setSelected(prev =>
    prev.size === filtered.length ? new Set() : new Set(filtered.map(u => u.id))
  )
  const toggleOne = id => setSelected(prev => {
    const next = new Set(prev)
    next.has(id) ? next.delete(id) : next.add(id)
    return next
  })
  const handleBulkDelete = async () => {
    const count = selected.size
    const ok = await confirm({
      title: `Delete ${count} User${count !== 1 ? 's' : ''}`,
      message: `Permanently delete ${count} selected user${count !== 1 ? 's' : ''}? This cannot be undone.`,
      confirmLabel: 'Delete',
    })
    if (!ok) return
    const ids = [...selected]
    await Promise.all(ids.map(id => api.delete(`/users/${id}/`).catch(() => {})))
    toast.success(`${ids.length} user${ids.length !== 1 ? 's' : ''} deleted.`)
    setSelected(new Set())
    await onRefresh()
  }

  const openCreate = () => {
    const defaultMinistry = ministries.find(m => m.code === 'MPM')
      || ministries.find(m => /prime minister/i.test(m.name))
    setForm({
      ...EMPTY_USER_FORM,
      ministry_id: defaultMinistry ? String(defaultMinistry.id) : '',
    })
    setDeptOptions([])
    setUnitOptions([])
    setError('')
    setModal('create')
  }
  const openEdit = u => {
    setTarget(u)
    setForm({
      username: u.username,
      email: u.email || '',
      password: '',
      first_name: u.first_name || '',
      last_name: u.last_name || '',
      role: u.role || 'psc_officer',
      ministry_id: u.ministry_id ?? '',
      department_id: u.department_id ?? '',
      unit_id: u.unit_id ?? '',
    })
    setError('')
    setModal('edit')
  }
  const openPw = u => {
    setTarget(u)
    setPwForm({ password: '' })
    setError('')
    setModal('password')
  }
  const close = () => {
    setModal(null)
    setError('')
  }

  const save = async () => {
    setLoading(true)
    setError('')
    try {
      const payload = {
        username: form.username,
        email: form.email,
        first_name: form.first_name,
        last_name: form.last_name,
        role: form.role,
        ministry_id: form.ministry_id || null,
        department_id: form.department_id || null,
        unit_id: form.unit_id || null,
      }
      if (modal === 'create') {
        await api.post('/users/', { ...payload, password: form.password })
        toast.success(`User "${form.username}" created successfully.`)
      } else {
        await api.patch(`/users/${target.id}/`, payload)
        toast.success(`User "${form.username}" updated.`)
      }
      await onRefresh()
      close()
    } catch (err) {
      const d = err.response?.data
      const msg = typeof d?.detail === 'string'
        ? d.detail
        : typeof d?.username?.[0] === 'string'
          ? d.username[0]
          : JSON.stringify(d) ?? 'Save failed.'
      setError(msg)
      toast.error(msg)
    } finally {
      setLoading(false)
    }
  }

  const savePw = async () => {
    setLoading(true)
    setError('')
    try {
      await api.post(`/users/${target.id}/set-password/`, { password: pwForm.password })
      toast.success(`Password updated for ${target?.username}.`)
      close()
    } catch (err) {
      const msg = err.response?.data?.detail ?? 'Failed to update password.'
      setError(msg)
      toast.error(msg)
    } finally {
      setLoading(false)
    }
  }

  const toggleActive = async u => {
    try {
      await api.post(`/users/${u.id}/set-active/`, { is_active: !u.is_active })
      await onRefresh()
      toast.success(`${u.username} ${u.is_active ? 'deactivated' : 'reactivated'}.`)
    } catch {
      toast.error('Failed to update account status.')
    }
  }

  const unlockUser = async u => {
    try {
      await api.post(`/users/${u.id}/unlock/`)
      await onRefresh()
      toast.success(`${u.username}'s account unlocked.`)
    } catch {
      toast.error('Failed to unlock account.')
    }
  }

  const forceMfaSetup = async u => {
    const ok = await confirm({
      title: 'Force authenticator app setup',
      message: `${u.username} will be required to set up their authenticator app (e.g. Microsoft Authenticator) on their next login`
        + `${u.two_factor_enabled ? ' — their current setup will be cleared and they must re-enroll.' : '.'}`,
      confirmLabel: 'Force setup',
    })
    if (!ok) return
    try {
      await api.post(`/users/${u.id}/force-mfa-setup/`)
      await onRefresh()
      toast.success(`${u.username} must set up their authenticator app on next login.`)
    } catch (err) {
      toast.error(err.response?.data?.detail ?? 'Failed to force MFA setup.')
    }
  }

  useEffect(() => {
    if (!modal || !form.ministry_id) {
      setDeptOptions([])
      return undefined
    }
    let cancelled = false
    setLoadingDepts(true)
    fetchAllPaginated('/departments/', { ministry: form.ministry_id })
      .then(rows => {
        if (!cancelled) setDeptOptions(rows)
      })
      .catch(() => {
        if (!cancelled) {
          setDeptOptions(
            departments.filter(d => Number(d.ministry) === Number(form.ministry_id)),
          )
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingDepts(false)
      })
    return () => { cancelled = true }
  }, [modal, form.ministry_id, departments])

  useEffect(() => {
    if (!modal || !form.department_id) {
      setUnitOptions([])
      return undefined
    }
    let cancelled = false
    fetchAllPaginated('/units/', { department: form.department_id })
      .then(rows => {
        if (!cancelled) setUnitOptions(rows)
      })
      .catch(() => {
        if (!cancelled) {
          setUnitOptions(
            units.filter(u => Number(u.department) === Number(form.department_id)),
          )
        }
      })
    return () => { cancelled = true }
  }, [modal, form.department_id, units])

  const availDepts = deptOptions
  const availUnits = unitOptions

  return (
    <div>
      <div className="flex flex-col sm:flex-row gap-3 mb-4">
        <div className="relative flex-1">
          <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
          <input
            className="input pl-9 text-sm"
            placeholder="Search username or email…"
            value={search}
            onChange={e => { setSearch(e.target.value); setSelected(new Set()) }}
          />
        </div>
        <select className="input text-sm w-full sm:w-48" value={roleFilter} onChange={e => { setRoleFilter(e.target.value); setSelected(new Set()) }}>
          <option value="">All roles</option>
          {ROLE_CHOICES.map(r => (
            <option key={r.value} value={r.value}>
              {r.label}
            </option>
          ))}
        </select>
        {selected.size > 0 && (
          <button type="button" onClick={handleBulkDelete} className="btn-danger py-2 px-4 text-sm whitespace-nowrap inline-flex items-center gap-1.5">
            <Trash2 size={14} /> Delete {selected.size}
          </button>
        )}
        <button type="button" onClick={openCreate} className="btn-gradient py-2 px-4 text-sm whitespace-nowrap inline-flex items-center gap-1.5">
          <Plus size={14} /> New User
        </button>
      </div>

      <div className="table-wrapper">
        <table className="table">
          <thead>
            <tr>
              <th className="w-10">
                <input
                  type="checkbox"
                  className="w-4 h-4 rounded"
                  checked={filtered.length > 0 && filtered.every(u => selected.has(u.id))}
                  onChange={toggleAll}
                />
              </th>
              <th>User</th>
              <th>Role</th>
              <th>Ministry / Dept / Unit</th>
              <th className="text-center">Active</th>
              <th className="sr-only">Actions</th>
            </tr>
          </thead>
          <tbody>
            {filtered.length === 0 && (
              <tr>
                <td colSpan={6} className="text-center py-10 text-slate-400 text-sm">
                  No users found.
                </td>
              </tr>
            )}
            {filtered.map(u => (
              <tr key={u.id} className={`${!u.is_active ? 'opacity-60' : ''} ${selected.has(u.id) ? 'bg-primary-50/50 dark:bg-primary-900/10' : ''}`}>
                <td>
                  <input
                    type="checkbox"
                    className="w-4 h-4 rounded"
                    checked={selected.has(u.id)}
                    onChange={() => toggleOne(u.id)}
                  />
                </td>
                <td className="px-4 py-3">
                  <div className="flex items-center gap-2.5">
                    <div className={`w-8 h-8 rounded-full flex items-center justify-center font-semibold text-xs flex-shrink-0 ${u.is_active ? 'bg-primary-100 dark:bg-primary-900/30 text-primary-700 dark:text-primary-300' : 'bg-slate-200 dark:bg-slate-700 text-slate-400'}`}>
                      {u.username.charAt(0).toUpperCase()}
                    </div>
                    <div>
                      <p className="font-medium text-slate-800 dark:text-slate-200 flex items-center gap-1.5 flex-wrap">
                        {u.username}
                        {u.role === 'psc_admin' && <Shield size={11} className="text-violet-500" />}
                        {!u.is_active && (
                          <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-medium bg-red-100 text-red-600 dark:bg-red-900/30 dark:text-red-400">
                            <UserX size={9} /> Deactivated
                          </span>
                        )}
                        {u.hard_locked ? (
                          <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-medium bg-red-100 text-red-600 dark:bg-red-900/30 dark:text-red-400" title="Permanently locked — superuser unlock required">
                            <Lock size={9} /> Locked (permanent)
                          </span>
                        ) : u.is_locked && (
                          <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-medium bg-orange-100 text-orange-600 dark:bg-orange-900/30 dark:text-orange-400">
                            <Lock size={9} /> Locked{u.failed_attempts > 0 ? ` (${u.failed_attempts})` : ''}
                          </span>
                        )}
                        {u.two_factor_enabled ? (
                          <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-medium bg-emerald-100 text-emerald-600 dark:bg-emerald-900/30 dark:text-emerald-400" title="Authenticator app enabled">
                            <Fingerprint size={9} /> MFA on
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-medium bg-slate-100 text-slate-500 dark:bg-slate-700 dark:text-slate-400" title="No authenticator app configured">
                            <Fingerprint size={9} /> MFA off
                          </span>
                        )}
                      </p>
                      <p className="text-xs text-slate-400">{u.email || '—'}</p>
                    </div>
                  </div>
                </td>
                <td>
                  <RoleBadge role={u.role} />
                </td>
                <td className="text-xs text-slate-500 dark:text-slate-400">
                  {u.ministry_name || '—'}
                  {u.department_name && (
                    <>
                      <br />
                      {u.department_name}
                    </>
                  )}
                  {u.unit_name && (
                    <>
                      <br />
                      <span className="text-primary-600 dark:text-primary-400">{u.unit_name}</span>
                    </>
                  )}
                </td>
                <td className="text-center">
                  <button
                    type="button"
                    onClick={() => toggleActive(u)}
                    title={u.is_active ? 'Deactivate account' : 'Reactivate account'}
                    className="inline-flex items-center gap-1 group"
                  >
                    {u.is_active ? (
                      <ToggleRight size={22} className="text-emerald-500 group-hover:text-emerald-600" />
                    ) : (
                      <ToggleLeft size={22} className="text-slate-300 dark:text-slate-600 group-hover:text-emerald-400" />
                    )}
                  </button>
                </td>
                <td>
                  <div className="flex items-center gap-0.5 justify-end">
                    <button
                      type="button"
                      onClick={() => openEdit(u)}
                      className="w-7 h-7 rounded-lg flex items-center justify-center text-slate-400 hover:text-cyan-600 hover:bg-cyan-50 dark:hover:bg-cyan-900/20 transition-colors"
                      title="Edit"
                    >
                      <Edit2 size={13} />
                    </button>
                    <button
                      type="button"
                      onClick={() => openPw(u)}
                      className="w-7 h-7 rounded-lg flex items-center justify-center text-slate-400 hover:text-primary-600 hover:bg-primary-50 dark:hover:bg-primary-900/20 transition-colors"
                      title="Reset password"
                    >
                      <KeyRound size={13} />
                    </button>
                    {u.is_locked && isSuperuser && (
                      <button
                        type="button"
                        onClick={() => unlockUser(u)}
                        className="w-7 h-7 rounded-lg flex items-center justify-center text-orange-400 hover:text-orange-600 hover:bg-orange-50 dark:hover:bg-orange-900/20 transition-colors"
                        title="Unlock account"
                      >
                        <UserCheck size={13} />
                      </button>
                    )}
                    {isSuperuser && (
                      <button
                        type="button"
                        onClick={() => forceMfaSetup(u)}
                        className="w-7 h-7 rounded-lg flex items-center justify-center text-slate-400 hover:text-emerald-600 hover:bg-emerald-50 dark:hover:bg-emerald-900/20 transition-colors"
                        title="Force authenticator app setup"
                      >
                        <Fingerprint size={13} />
                      </button>
                    )}
                    {u.is_locked && !isSuperuser && (
                      <span
                        className="w-7 h-7 rounded-lg flex items-center justify-center text-slate-300 dark:text-slate-600"
                        title="Only a super administrator can unlock accounts"
                      >
                        <Lock size={13} />
                      </span>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-slate-400 mt-3">
        {filtered.length} of {users.length} users
      </p>

      {(modal === 'create' || modal === 'edit') && (
        <Modal title={modal === 'create' ? 'New User' : `Edit — ${target?.username}`} onClose={close}>
          <ErrorBanner error={error} />
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">Username *</label>
                <input
                  className="input text-sm"
                  value={form.username}
                  onChange={e => setForm(f => ({ ...f, username: e.target.value }))}
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">Email</label>
                <input
                  type="email"
                  className="input text-sm"
                  value={form.email}
                  onChange={e => setForm(f => ({ ...f, email: e.target.value }))}
                />
              </div>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">First Name</label>
                <input
                  className="input text-sm"
                  value={form.first_name}
                  onChange={e => setForm(f => ({ ...f, first_name: e.target.value }))}
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">Last Name</label>
                <input
                  className="input text-sm"
                  value={form.last_name}
                  onChange={e => setForm(f => ({ ...f, last_name: e.target.value }))}
                />
              </div>
            </div>
            {modal === 'create' && (
              <div>
                <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">Password *</label>
                <input
                  type="password"
                  className="input text-sm"
                  minLength={8}
                  value={form.password}
                  onChange={e => setForm(f => ({ ...f, password: e.target.value }))}
                  placeholder="Min 8 characters"
                />
              </div>
            )}
            <div>
              <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">Role *</label>
              <select className="input text-sm" value={form.role} onChange={e => setForm(f => ({ ...f, role: e.target.value }))}>
                {ROLE_CHOICES.map(r => (
                  <option key={r.value} value={r.value}>
                    {r.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">Ministry</label>
                <select
                  className="input text-sm"
                  value={form.ministry_id}
                  onChange={e => setForm(f => ({ ...f, ministry_id: e.target.value, department_id: '', unit_id: '' }))}
                >
                  <option value="">— None —</option>
                  {ministries.map(m => (
                    <option key={m.id} value={m.id}>
                      {m.name}{m.code ? ` (${m.code})` : ''}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">Department</label>
                <select
                  className="input text-sm"
                  value={form.department_id}
                  onChange={e => setForm(f => ({ ...f, department_id: e.target.value, unit_id: '' }))}
                  disabled={!form.ministry_id || loadingDepts}
                >
                  <option value="">
                    {loadingDepts ? 'Loading departments…' : '— None —'}
                  </option>
                  {availDepts.length === 0 && form.ministry_id && !loadingDepts && (
                    <option value="" disabled>
                      No departments — use MPM (not OPM) for OPSC staff
                    </option>
                  )}
                  {availDepts.map(d => (
                    <option key={d.id} value={d.id}>
                      {d.name}{d.code ? ` (${d.code})` : ''}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">Unit</label>
              <select
                className="input text-sm"
                value={form.unit_id}
                onChange={e => setForm(f => ({ ...f, unit_id: e.target.value }))}
                disabled={!form.department_id}
              >
                <option value="">— None —</option>
                {availUnits.map(u => (
                  <option key={u.id} value={u.id}>
                    {u.name}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <div className="flex justify-end gap-2 mt-5">
            <button type="button" onClick={close} className="btn-outline py-2 px-4 text-sm">
              Cancel
            </button>
            <button type="button" onClick={save} disabled={loading} className="btn-gradient py-2 px-4 text-sm disabled:opacity-60">
              {loading ? 'Saving…' : 'Save'}
            </button>
          </div>
        </Modal>
      )}

      {modal === 'password' && (
        <Modal title={`Reset Password — ${target?.username}`} onClose={close}>
          <ErrorBanner error={error} />
          <p className="text-sm text-slate-500 dark:text-slate-400 mb-4">
            Set a new password for this account. The user will need to use it on their next sign-in.
          </p>
          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">New Password *</label>
            <input
              type="password"
              className="input text-sm"
              minLength={8}
              placeholder="Min 8 characters"
              value={pwForm.password}
              onChange={e => setPwForm({ password: e.target.value })}
            />
          </div>
          <div className="flex justify-end gap-2 mt-5">
            <button type="button" onClick={close} className="btn-outline py-2 px-4 text-sm">
              Cancel
            </button>
            <button
              type="button"
              onClick={savePw}
              disabled={loading || pwForm.password.length < 8}
              className="btn-gradient py-2 px-4 text-sm disabled:opacity-60"
            >
              {loading ? 'Saving…' : 'Set Password'}
            </button>
          </div>
        </Modal>
      )}
    </div>
  )
}

function RolesTab({ roleDefs, permissions, onRefresh }) {
  const toast = useToast()
  const [selected, setSelected] = useState(null)
  const [desc, setDesc] = useState('')
  const [checked, setChecked] = useState(new Set())
  const [agendaSections, setAgendaSections] = useState([])
  const [agendaChecked, setAgendaChecked] = useState(new Set())
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)

  useEffect(() => {
    api.get('/agenda-sections/', { params: { active_only: '1' } })
      .then(({ data }) => {
        const list = (data.results ?? data).slice().sort(
          (a, b) => a.display_order - b.display_order || a.id - b.id,
        )
        setAgendaSections(list)
      })
      .catch(() => {})
  }, [])

  const openRole = rd => {
    setSelected(rd)
    setDesc(rd.description)
    setChecked(new Set(rd.permissions.map(p => p.id)))
    setAgendaChecked(new Set(rd.agenda_section_ids || []))
    setError('')
    setSaved(false)
  }

  const toggleAgendaSection = id => {
    setAgendaChecked(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
    setSaved(false)
  }

  const toggle = id => {
    setChecked(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
    setSaved(false)
  }

  const save = async () => {
    if (!selected) return
    setLoading(true)
    setError('')
    setSaved(false)
    try {
      await api.patch(`/role-defs/${selected.id}/`, {
        description: desc,
        permission_ids: [...checked],
        agenda_section_ids: [...agendaChecked],
      })
      await onRefresh()
      setSaved(true)
      toast.success('Role updated.')
      setTimeout(() => setSaved(false), 2500)
    } catch (err) {
      const msg = err.response?.data?.detail ?? 'Save failed.'
      setError(msg)
      toast.error(msg)
    } finally {
      setLoading(false)
    }
  }

  const grouped = PERM_CATEGORIES.map(cat => ({
    ...cat,
    perms: permissions.filter(p => p.category === cat.value),
  })).filter(g => g.perms.length > 0)

  return (
    <div className="grid xl:grid-cols-5 gap-6">
      <div className="xl:col-span-2 space-y-2">
        <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-3">
          System Roles
        </p>
        {roleDefs.map(rd => (
          <button
            key={rd.id}
            type="button"
            onClick={() => openRole(rd)}
            className={`w-full text-left rounded-xl px-4 py-3.5 transition-all border ${
              selected?.id === rd.id
                ? 'border-primary-300 dark:border-primary-700 bg-primary-50 dark:bg-primary-900/20'
                : 'border-slate-200 dark:border-slate-700 hover:border-slate-300 dark:hover:border-slate-600 hover:bg-slate-50 dark:hover:bg-slate-800/40'
            }`}
          >
            <div className="flex items-center justify-between mb-1.5">
              <RoleBadge role={rd.role} />
              {rd.is_builtin && (
                <span className="text-[10px] text-slate-400 flex items-center gap-1">
                  <Lock size={9} /> built-in
                </span>
              )}
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400 line-clamp-2 leading-relaxed">
              {rd.description || 'No description.'}
            </p>
            <div className="flex items-center gap-3 mt-2 text-xs text-slate-400">
              <span>{rd.permissions.length} permissions</span>
              <span>
                {rd.user_count} user{rd.user_count !== 1 ? 's' : ''}
              </span>
            </div>
          </button>
        ))}
      </div>

      <div className="xl:col-span-3">
        {!selected ? (
          <div className="rounded-xl border-2 border-dashed border-slate-200 dark:border-slate-700 flex items-center justify-center h-64 text-slate-400 text-sm">
            Select a role to view and edit its permissions
          </div>
        ) : (
          <div className="card p-0 overflow-hidden">
            <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
              <div>
                <RoleBadge role={selected.role} />
                <span className="ml-2 text-xs text-slate-400">
                  {selected.user_count} user{selected.user_count !== 1 ? 's' : ''}
                </span>
              </div>
              <div className="flex items-center gap-2">
                {saved && (
                  <span className="flex items-center gap-1 text-xs text-emerald-600 dark:text-emerald-400">
                    <CheckCircle2 size={13} /> Saved
                  </span>
                )}
                <button type="button" onClick={save} disabled={loading} className="btn-gradient py-1.5 px-3 text-xs disabled:opacity-60">
                  {loading ? 'Saving…' : 'Save Changes'}
                </button>
              </div>
            </div>
            <div className="p-5 space-y-5">
              <ErrorBanner error={error} />
              <div>
                <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1.5">Role Description</label>
                <textarea
                  rows={3}
                  className="input text-sm resize-none"
                  value={desc}
                  onChange={e => {
                    setDesc(e.target.value)
                    setSaved(false)
                  }}
                />
              </div>
              <div>
                <div className="flex items-center justify-between mb-3">
                  <label className="text-xs font-medium text-slate-700 dark:text-slate-300">
                    Permissions ({checked.size} assigned)
                  </label>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        setChecked(new Set(permissions.map(p => p.id)))
                        setSaved(false)
                      }}
                      className="text-xs text-primary-600 dark:text-primary-400 hover:underline"
                    >
                      Select all
                    </button>
                    <span className="text-slate-300 dark:text-slate-600">|</span>
                    <button
                      type="button"
                      onClick={() => {
                        setChecked(new Set())
                        setSaved(false)
                      }}
                      className="text-xs text-slate-500 hover:underline"
                    >
                      Clear all
                    </button>
                  </div>
                </div>
                {permissions.some(p => p.is_enforced === false) && (
                  <div className="flex items-start gap-2 mb-3 rounded-lg border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/30 px-3 py-2">
                    <AlertTriangle size={13} className="text-amber-500 mt-0.5 shrink-0" />
                    <p className="text-[11px] text-amber-700 dark:text-amber-300 leading-relaxed">
                      Permissions marked <strong>Not enforced</strong> aren't checked anywhere in the
                      code yet — toggling them here has no effect on what this role can actually do.
                      The submission workflow (create, edit, transition stages, forward to Commission,
                      record decisions) is governed by fixed role logic, not this screen.
                    </p>
                  </div>
                )}
                <div className="space-y-4 max-h-72 overflow-y-auto pr-1">
                  {grouped.map(({ value, label, perms }) => (
                    <div key={value}>
                      <p className="text-[10px] font-semibold text-slate-400 uppercase tracking-wide mb-2">{label}</p>
                      <div className="space-y-1">
                        {perms.map(p => (
                          <label
                            key={p.id}
                            className="flex items-start gap-2.5 cursor-pointer rounded-lg px-2 py-1.5 hover:bg-slate-50 dark:hover:bg-slate-800/40 transition-colors"
                          >
                            <div
                              role="presentation"
                              onClick={() => toggle(p.id)}
                              className={`w-4 h-4 mt-0.5 rounded border-2 flex items-center justify-center flex-shrink-0 transition-colors cursor-pointer ${
                                checked.has(p.id) ? 'bg-primary-600 border-primary-600' : 'border-slate-300 dark:border-slate-600'
                              }`}
                            >
                              {checked.has(p.id) && <Check size={10} className="text-white" />}
                            </div>
                            <div>
                              <p className="text-xs font-medium text-slate-700 dark:text-slate-300 flex items-center gap-1.5">
                                {p.label}
                                {p.is_enforced === false && (
                                  <span
                                    title="Not checked anywhere in the code — toggling this has no effect on system behavior."
                                    className="text-[9px] font-semibold uppercase tracking-wide px-1.5 py-0.5 rounded bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300"
                                  >
                                    Not enforced
                                  </span>
                                )}
                              </p>
                              {p.description && <p className="text-[11px] text-slate-400 leading-snug">{p.description}</p>}
                            </div>
                          </label>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
              <div>
                <div className="flex items-center justify-between mb-3">
                  <label className="text-xs font-medium text-slate-700 dark:text-slate-300">
                    Agenda sections — receive submissions ({agendaChecked.size} selected)
                  </label>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        setAgendaChecked(new Set(
                          agendaSections.filter(s => !s.is_special).map(s => s.id),
                        ))
                        setSaved(false)
                      }}
                      className="text-xs text-primary-600 dark:text-primary-400 hover:underline"
                    >
                      All lodge sections
                    </button>
                    <span className="text-slate-300 dark:text-slate-600">|</span>
                    <button
                      type="button"
                      onClick={() => {
                        setAgendaChecked(new Set())
                        setSaved(false)
                      }}
                      className="text-xs text-slate-500 hover:underline"
                    >
                      Clear
                    </button>
                  </div>
                </div>
                <p className="text-[11px] text-slate-500 dark:text-slate-400 mb-2 leading-relaxed">
                  When a ministry lodges a submission under an agenda section, users with this role are
                  notified. If none are selected for a section, the system uses the default routed-unit
                  manager (e.g. ODU Manager for structure cases).
                </p>
                {agendaSections.length === 0 ? (
                  <p className="text-xs text-slate-400 py-4 text-center rounded-lg border border-dashed border-slate-200 dark:border-slate-700">
                    No agenda sections loaded. Configure sections under Administration → Agenda sections.
                  </p>
                ) : (
                  <div className="space-y-1 max-h-56 overflow-y-auto pr-1 border border-slate-100 dark:border-slate-800 rounded-lg p-2">
                    {agendaSections.map(section => (
                      <label
                        key={section.id}
                        className="flex items-start gap-2.5 cursor-pointer rounded-lg px-2 py-1.5 hover:bg-slate-50 dark:hover:bg-slate-800/40 transition-colors"
                      >
                        <div
                          role="presentation"
                          onClick={() => toggleAgendaSection(section.id)}
                          className={`w-4 h-4 mt-0.5 rounded border-2 flex items-center justify-center flex-shrink-0 transition-colors cursor-pointer ${
                            agendaChecked.has(section.id)
                              ? 'bg-primary-600 border-primary-600'
                              : 'border-slate-300 dark:border-slate-600'
                          }`}
                        >
                          {agendaChecked.has(section.id) && <Check size={10} className="text-white" />}
                        </div>
                        <div className="min-w-0">
                          <p className="text-xs font-medium text-slate-700 dark:text-slate-300 leading-snug">
                            {section.label}
                          </p>
                          <p className="text-[10px] text-slate-400">
                            <code>{section.code}</code>
                            {section.is_special && (
                              <span className="ml-1.5 text-amber-600 dark:text-amber-400">meeting only</span>
                            )}
                          </p>
                        </div>
                      </label>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

const EMPTY_PERM = { code: '', label: '', category: 'administration', description: '' }

function PermissionsTab({ permissions, onRefresh }) {
  const toast = useToast()
  const confirm = useConfirm()
  const [search, setSearch] = useState('')
  const [catFilt, setCatFilt] = useState('')
  const [modal, setModal] = useState(null)
  const [target, setTarget] = useState(null)
  const [form, setForm] = useState(EMPTY_PERM)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const filtered = permissions.filter(p => {
    const q = search.toLowerCase()
    const matchQ = !q || p.code.toLowerCase().includes(q) || p.label.toLowerCase().includes(q)
    const matchC = !catFilt || p.category === catFilt
    return matchQ && matchC
  })

  const openCreate = () => {
    setForm(EMPTY_PERM)
    setError('')
    setModal('create')
  }
  const openEdit = p => {
    setTarget(p)
    setForm({ code: p.code, label: p.label, category: p.category, description: p.description })
    setError('')
    setModal('edit')
  }
  const close = () => {
    setModal(null)
    setError('')
  }

  const save = async () => {
    setLoading(true)
    setError('')
    try {
      if (modal === 'create') {
        await api.post('/permissions/', form)
        toast.success(`Permission "${form.code}" created.`)
      } else {
        await api.patch(`/permissions/${target.id}/`, form)
        toast.success(`Permission "${form.code}" updated.`)
      }
      await onRefresh()
      close()
    } catch (err) {
      const d = err.response?.data
      const msg = typeof d?.code?.[0] === 'string' ? d.code[0] : d?.detail ?? 'Save failed.'
      setError(msg)
      toast.error(msg)
    } finally {
      setLoading(false)
    }
  }

  const del = async p => {
    if (p.is_builtin) return
    const ok = await confirm({
      title: 'Delete permission?',
      message: `"${p.code}" will be removed from all roles. This cannot be undone.`,
      confirmLabel: 'Delete',
      variant: 'danger',
    })
    if (!ok) return
    try {
      await api.delete(`/permissions/${p.id}/`)
      await onRefresh()
      toast.success(`Permission "${p.code}" deleted.`)
    } catch (err) {
      toast.error(err.response?.data?.detail ?? 'Delete failed.')
    }
  }

  const grouped = PERM_CATEGORIES.map(cat => ({
    ...cat,
    perms: filtered.filter(p => p.category === cat.value),
  })).filter(g => g.perms.length > 0)

  return (
    <div>
      <div className="flex flex-col sm:flex-row gap-3 mb-4">
        <div className="relative flex-1">
          <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
          <input
            className="input pl-9 text-sm"
            placeholder="Search code or label…"
            value={search}
            onChange={e => setSearch(e.target.value)}
          />
        </div>
        <select className="input text-sm w-full sm:w-52" value={catFilt} onChange={e => setCatFilt(e.target.value)}>
          <option value="">All categories</option>
          {PERM_CATEGORIES.map(c => (
            <option key={c.value} value={c.value}>
              {c.label}
            </option>
          ))}
        </select>
        <button type="button" onClick={openCreate} className="btn-gradient py-2 px-4 text-sm whitespace-nowrap inline-flex items-center gap-1.5">
          <Plus size={14} /> New Permission
        </button>
      </div>

      <div className="space-y-5">
        {grouped.length === 0 && <p className="text-center text-slate-400 text-sm py-10">No permissions found.</p>}
        {grouped.map(({ value, label, perms }) => (
          <div key={value}>
            <div className="flex items-center gap-2 mb-2">
              <CatBadge cat={value} />
              <span className="text-xs text-slate-400">
                {perms.length} permission{perms.length !== 1 ? 's' : ''}
              </span>
            </div>
            <div className="table-wrapper">
              <table className="table">
                <thead>
                  <tr>
                    <th>Code</th>
                    <th>Label</th>
                    <th className="hidden md:table-cell">Description</th>
                    <th className="text-center">Built-in</th>
                    <th className="text-center">Enforced</th>
                    <th className="sr-only">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {perms.map(p => (
                    <tr key={p.id}>
                      <td>
                        <code className="text-xs bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 px-1.5 py-0.5 rounded">
                          {p.code}
                        </code>
                      </td>
                      <td className="font-medium text-slate-700 dark:text-slate-300 text-xs">{p.label}</td>
                      <td className="text-xs text-slate-400 hidden md:table-cell max-w-xs truncate">
                        {p.description || '—'}
                      </td>
                      <td className="text-center">
                        {p.is_builtin ? (
                          <Lock size={13} className="text-slate-400 mx-auto" />
                        ) : (
                          <span className="text-slate-300 dark:text-slate-600">—</span>
                        )}
                      </td>
                      <td className="text-center">
                        {p.is_enforced === false ? (
                          <span
                            title="No code path checks this permission — assigning it to a role has no effect on system behavior."
                            className="text-[9px] font-semibold uppercase tracking-wide px-1.5 py-0.5 rounded bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300"
                          >
                            Not yet
                          </span>
                        ) : (
                          <CheckCircle2 size={13} className="text-emerald-500 mx-auto" />
                        )}
                      </td>
                      <td>
                        <div className="flex items-center gap-0.5 justify-end">
                          <button
                            type="button"
                            onClick={() => openEdit(p)}
                            className="w-7 h-7 rounded-lg flex items-center justify-center text-slate-400 hover:text-cyan-600 hover:bg-cyan-50 dark:hover:bg-cyan-900/20 transition-colors"
                            title="Edit"
                          >
                            <Edit2 size={13} />
                          </button>
                          {!p.is_builtin && (
                            <button
                              type="button"
                              onClick={() => del(p)}
                              className="w-7 h-7 rounded-lg flex items-center justify-center text-slate-400 hover:text-red-500 hover:bg-red-50 dark:hover:bg-red-900/20 transition-colors"
                              title="Delete"
                            >
                              <Trash2 size={13} />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ))}
      </div>
      <p className="text-xs text-slate-400 mt-3">
        {filtered.length} of {permissions.length} permissions
      </p>

      {(modal === 'create' || modal === 'edit') && (
        <Modal title={modal === 'create' ? 'New Permission' : `Edit — ${target?.code}`} onClose={close}>
          <ErrorBanner error={error} />
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">Code *</label>
                <input
                  className="input text-sm"
                  placeholder="e.g. view_submissions"
                  value={form.code}
                  onChange={e => setForm(f => ({ ...f, code: e.target.value }))}
                  disabled={modal === 'edit' && target?.is_builtin}
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">Category *</label>
                <select className="input text-sm" value={form.category} onChange={e => setForm(f => ({ ...f, category: e.target.value }))}>
                  {PERM_CATEGORIES.map(c => (
                    <option key={c.value} value={c.value}>
                      {c.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">Label *</label>
              <input
                className="input text-sm"
                placeholder="Human-readable label"
                value={form.label}
                onChange={e => setForm(f => ({ ...f, label: e.target.value }))}
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">Description</label>
              <textarea
                rows={2}
                className="input text-sm resize-none"
                placeholder="What does this permission grant?"
                value={form.description}
                onChange={e => setForm(f => ({ ...f, description: e.target.value }))}
              />
            </div>
          </div>
          <div className="flex justify-end gap-2 mt-5">
            <button type="button" onClick={close} className="btn-outline py-2 px-4 text-sm">
              Cancel
            </button>
            <button
              type="button"
              onClick={save}
              disabled={loading || !form.code || !form.label}
              className="btn-gradient py-2 px-4 text-sm disabled:opacity-60"
            >
              {loading ? 'Saving…' : 'Save'}
            </button>
          </div>
        </Modal>
      )}
    </div>
  )
}

export function APIKeysTab({ apiKeys, users, onRefresh }) {
  const toast = useToast()
  const confirm = useConfirm()
  const [modal, setModal] = useState(null)
  const [form, setForm] = useState({ name: '', user: '' })
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [newKey, setNewKey] = useState('')

  const openCreate = () => {
    setForm({ name: '', user: '' })
    setNewKey('')
    setError('')
    setModal('create')
  }
  const close = () => {
    setModal(null)
    setError('')
    setNewKey('')
  }
  const save = async () => {
    setLoading(true)
    setError('')
    try {
      const res = await api.post('/api-keys/', form)
      setNewKey(res.data.key)
      await onRefresh()
      toast.success(`API key "${form.name}" generated.`)
    } catch (err) {
      const msg = err.response?.data?.detail ?? 'Failed to generate key.'
      setError(msg)
      toast.error(msg)
    } finally {
      setLoading(false)
    }
  }
  const del = async k => {
    const ok = await confirm({
      title: 'Revoke API key?',
      message: `"${k.name}" will be permanently deleted and any integrations using it will stop working.`,
      confirmLabel: 'Revoke',
      variant: 'danger',
    })
    if (!ok) return
    try {
      await api.delete(`/api-keys/${k.id}/`)
      await onRefresh()
      toast.success(`API key "${k.name}" revoked.`)
    } catch {
      toast.error('Failed to revoke key.')
    }
  }
  const toggleActive = async k => {
    try {
      await api.patch(`/api-keys/${k.id}/`, { is_active: !k.is_active })
      await onRefresh()
      toast.success(`API key "${k.name}" ${k.is_active ? 'disabled' : 'enabled'}.`)
    } catch {
      toast.error('Failed to update key status.')
    }
  }

  return (
    <div>
      <div className="flex justify-between items-center mb-4">
        <p className="text-sm text-slate-500">API keys allow external systems to interact with the SCDMS API.</p>
        <button type="button" onClick={openCreate} className="btn-gradient py-2 px-4 text-sm inline-flex items-center gap-1.5">
          <Plus size={14} /> New API Key
        </button>
      </div>
      <div className="table-wrapper">
        <table className="table">
          <thead>
            <tr>
              <th>Key Name</th>
              <th>Owner</th>
              <th>Created</th>
              <th>Last Used</th>
              <th className="text-center">Active</th>
              <th className="sr-only">Actions</th>
            </tr>
          </thead>
          <tbody>
            {apiKeys.length === 0 && (
              <tr><td colSpan={6} className="text-center py-10 text-slate-400">No API keys found.</td></tr>
            )}
            {apiKeys.map(k => (
              <tr key={k.id}>
                <td className="font-medium text-slate-800 dark:text-slate-200">{k.name}</td>
                <td className="text-slate-500 dark:text-slate-400">{k.user_username}</td>
                <td className="text-xs text-slate-500 dark:text-slate-400">{new Date(k.created_at).toLocaleDateString()}</td>
                <td className="text-xs text-slate-500 dark:text-slate-400">{k.last_used_at ? new Date(k.last_used_at).toLocaleString() : 'Never'}</td>
                <td className="text-center">
                  <button type="button" onClick={() => toggleActive(k)}>
                    {k.is_active ? <ToggleRight size={22} className="text-emerald-500" /> : <ToggleLeft size={22} className="text-slate-300 dark:text-slate-600" />}
                  </button>
                </td>
                <td>
                  <div className="flex items-center gap-0.5 justify-end">
                    <button
                      type="button"
                      onClick={() => del(k)}
                      className="w-7 h-7 rounded-lg flex items-center justify-center text-slate-400 hover:text-red-500 hover:bg-red-50 dark:hover:bg-red-900/20 transition-colors"
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {modal === 'create' && (
        <Modal title="Generate New API Key" onClose={close}>
          <ErrorBanner error={error} />
          {!newKey ? (
            <div className="space-y-4">
              <div>
                <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">Key Name *</label>
                <input className="input text-sm" placeholder="e.g. Stats Tool" value={form.name} onChange={e => setForm({...form, name: e.target.value})} />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">Owner User *</label>
                <select className="input text-sm" value={form.user} onChange={e => setForm({...form, user: e.target.value})}>
                  <option value="">— Select User —</option>
                  {users.map(u => <option key={u.id} value={u.id}>{u.username}</option>)}
                </select>
              </div>
              <div className="flex justify-end gap-2 mt-5">
                <button type="button" onClick={close} className="btn-outline py-2 px-4 text-sm">Cancel</button>
                <button type="button" onClick={save} disabled={loading || !form.name || !form.user} className="btn-gradient py-2 px-4 text-sm">Generate</button>
              </div>
            </div>
          ) : (
            <div className="space-y-4">
              <div className="bg-amber-50 dark:bg-amber-900/20 border border-amber-200 p-4 rounded-lg">
                <p className="text-xs text-amber-800 dark:text-amber-300 font-medium mb-2">Copy this key now. It will NOT be shown again.</p>
                <div className="bg-white dark:bg-slate-900 p-3 rounded border font-mono text-sm break-all select-all">{newKey}</div>
              </div>
              <button type="button" onClick={close} className="btn-primary w-full py-2 text-sm">I have copied it</button>
            </div>
          )}
        </Modal>
      )}
    </div>
  )
}

// ── Cron schedule presets (backup + email dispatch) ───────────────────────────
const SCHEDULE_PRESETS = [
  { label: 'Disabled', value: '' },
  { label: 'Every hour', value: '0 * * * *' },
  { label: 'Daily at midnight', value: '0 0 * * *' },
  { label: 'Daily at 6:00 AM', value: '0 6 * * *' },
  { label: 'Daily at 8:00 AM', value: '0 8 * * *' },
  { label: 'Daily at 11:00 PM', value: '0 23 * * *' },
  { label: 'Weekly — Sunday midnight', value: '0 0 * * 0' },
  { label: 'Weekly — Friday 6 PM', value: '0 18 * * 5' },
  { label: 'Monthly — 1st at midnight', value: '0 0 1 * *' },
  { label: 'Custom', value: '__custom__' },
]

export function SettingsTab({ settings, onRefresh }) {
  const toast = useToast()
  const confirm = useConfirm()
  const { user } = useAuth()
  const { refreshFeedbackStatus } = useTheme()
  const [form, setForm] = useState({})
  const [loading, setLoading] = useState(false)
  const [success, setSuccess] = useState('')
  const [error, setError] = useState('')
  const [lockoutStats, setLockoutStats] = useState({ failure_limit: 3, cooloff_minutes: 15, locked_accounts: 0, hard_locked_accounts: 0 })
  const isSuperuser = Boolean(user?.is_superuser)
  const [lockoutLoading, setLockoutLoading] = useState(false)
  const [resetLoading, setResetLoading] = useState(false)
  const [testEmailTo, setTestEmailTo] = useState('')
  const [testEmailLoading, setTestEmailLoading] = useState(false)
  const [smtpPasswordConfigured, setSmtpPasswordConfigured] = useState(false)
  const [mailGoesNowhere, setMailGoesNowhere] = useState(false)
  const [geminiKeyConfigured, setGeminiKeyConfigured] = useState(false)
  const [aiStatus, setAiStatus] = useState({ model_haiku: '', model_sonnet: '', source: 'none' })
  const [testAiLoading, setTestAiLoading] = useState(false)
  const smtpPasswordRef = useRef(null)
  const geminiKeyRef = useRef(null)
  const [emailSchedule, setEmailSchedule] = useState({
    enabled: true,
    cron_expr: '0 8 * * *',
    next_run: null,
  })
  const [emailSchedulePreset, setEmailSchedulePreset] = useState('0 8 * * *')
  const [emailCustomCron, setEmailCustomCron] = useState('')
  const [emailScheduleLoading, setEmailScheduleLoading] = useState(false)
  const [emailDispatchLoading, setEmailDispatchLoading] = useState(false)

  const fetchEmailSchedule = useCallback(async () => {
    try {
      const res = await api.get('/settings/email-schedule/')
      const s = res.data
      setEmailSchedule(s)
      const preset = SCHEDULE_PRESETS.find(
        p => p.value === s.cron_expr && p.value !== '__custom__'
      )
      setEmailSchedulePreset(
        s.enabled
          ? (preset ? preset.value : (s.cron_expr ? '__custom__' : ''))
          : ''
      )
      setEmailCustomCron(s.cron_expr || '')
    } catch {
      /* best-effort */
    }
  }, [])

  const fetchSmtpStatus = useCallback(async () => {
    try {
      const res = await api.get('/settings/smtp-status/')
      setMailGoesNowhere(Boolean(res.data?.mail_goes_nowhere))
      setSmtpPasswordConfigured(Boolean(res.data?.password_configured))
    } catch {
      /* best-effort */
    }
  }, [])

  const fetchAiStatus = useCallback(async () => {
    try {
      const res = await api.get('/settings/ai-status/')
      setGeminiKeyConfigured(Boolean(res.data?.api_key_configured))
      setAiStatus(res.data || {})
    } catch {
      /* best-effort */
    }
  }, [])

  const readSmtpPasswordInput = () =>
    (smtpPasswordRef.current?.value || form.SMTP_PASSWORD || '').trim()

  const readGeminiKeyInput = () =>
    (geminiKeyRef.current?.value || form.GEMINI_API_KEY || '').trim()

  const buildSavePayload = () => {
    const payload = { ...form }
    const pwd = readSmtpPasswordInput()
    if (pwd) payload.SMTP_PASSWORD = pwd
    const aiKey = readGeminiKeyInput()
    if (aiKey) payload.GEMINI_API_KEY = aiKey
    return payload
  }

  const fetchLockoutStats = useCallback(async () => {
    try {
      const res = await api.get('/users/lockout-stats/')
      setLockoutStats(res.data)
    } catch {
      /* best-effort */
    }
  }, [])

  useEffect(() => {
    fetchLockoutStats()
    fetchSmtpStatus()
    fetchAiStatus()
    fetchEmailSchedule()
  }, [fetchLockoutStats, fetchSmtpStatus, fetchAiStatus, fetchEmailSchedule])

  useEffect(() => {
    if (user?.email && !testEmailTo) setTestEmailTo(user.email)
  }, [user?.email, testEmailTo])

  useEffect(() => {
    const s = {}
    settings.forEach(item => { s[item.key] = item.value })
    const defaults = ['ENABLE_USER_FEEDBACK', 'INTAKE_RECEPTIONIST_ENABLED', 'INTAKE_HR_ENABLED', 'DG_EMAIL_APPROVAL_ENABLED', 'DG_EMAIL_APPROVAL_MINISTRIES', 'DG_APPROVAL_REQUIRE_PIN', 'AI_PACKAGE_VALIDATION_ENABLED', 'AI_CHECKLIST_AUTOFILL_ENABLED', 'AI_BLOCK_UNMASKED_NAMES', 'AI_BLOCK_SENSITIVE_CASES', 'AI_EXTRA_NAMES', 'AI_EXTRA_VOCABULARY', 'AI_DRY_RUN', 'GEMINI_API_KEY', 'TWO_FACTOR_REQUIRED', 'SMTP_HOST', 'SMTP_PORT', 'SMTP_USER', 'SMTP_PASSWORD', 'SMTP_TLS', 'SMTP_SSL', 'DEFAULT_FROM_EMAIL', 'AXES_FAILURE_LIMIT', 'AXES_COOLOFF_MINUTES', 'LOGIN_RATE_LIMIT', 'PASSWORD_MIN_LENGTH', 'PASSWORD_REQUIRE_UPPERCASE', 'PASSWORD_REQUIRE_LOWERCASE', 'PASSWORD_REQUIRE_DIGITS', 'PASSWORD_REQUIRE_SPECIAL', 'PASSWORD_HISTORY_COUNT', 'PASSWORD_MAX_AGE_DAYS']
    defaults.forEach(k => { if (s[k] === undefined) s[k] = '' })
    if (s.ENABLE_USER_FEEDBACK === '') s.ENABLE_USER_FEEDBACK = 'true'
    if (s.INTAKE_RECEPTIONIST_ENABLED === '') s.INTAKE_RECEPTIONIST_ENABLED = 'true'
    if (s.INTAKE_HR_ENABLED === '') s.INTAKE_HR_ENABLED = 'true'
    if (s.DG_EMAIL_APPROVAL_ENABLED === '') s.DG_EMAIL_APPROVAL_ENABLED = 'false'
    if (s.DG_APPROVAL_REQUIRE_PIN === '') s.DG_APPROVAL_REQUIRE_PIN = 'true'
    if (s.AI_PACKAGE_VALIDATION_ENABLED === '') s.AI_PACKAGE_VALIDATION_ENABLED = 'true'
    if (s.AI_CHECKLIST_AUTOFILL_ENABLED === '') s.AI_CHECKLIST_AUTOFILL_ENABLED = 'true'
    // Mirrors tracker/ai/privacy.py: the leftover-name check is on unless switched off.
    if (s.AI_BLOCK_UNMASKED_NAMES === '') s.AI_BLOCK_UNMASKED_NAMES = 'true'
    if (s.AI_BLOCK_SENSITIVE_CASES === '') s.AI_BLOCK_SENSITIVE_CASES = 'true'
    if (s.AI_DRY_RUN === '') s.AI_DRY_RUN = 'false'
    // Mirrors the backend's fallback (mfa_globally_enabled()) so the toggle reflects
    // real enforcement — not "off" — before a super admin has ever saved this setting.
    if (s.TWO_FACTOR_REQUIRED === '') s.TWO_FACTOR_REQUIRED = 'true'
    if (!s.PASSWORD_MIN_LENGTH)    s.PASSWORD_MIN_LENGTH    = '8'
    if (!s.PASSWORD_HISTORY_COUNT) s.PASSWORD_HISTORY_COUNT = '5'
    if (s.PASSWORD_MAX_AGE_DAYS === '') s.PASSWORD_MAX_AGE_DAYS = '0'
    if (!s.AXES_FAILURE_LIMIT) s.AXES_FAILURE_LIMIT = '3'
    if (!s.AXES_COOLOFF_MINUTES) s.AXES_COOLOFF_MINUTES = '15'
    setForm(prev => ({
      ...s,
      // Never repopulate secrets from the API; keep what the user is typing.
      SMTP_PASSWORD: prev.SMTP_PASSWORD || '',
      GEMINI_API_KEY: prev.GEMINI_API_KEY || '',
    }))
  }, [settings])

  const geminiConfigured = (settings || []).some(
    item => item.key === 'GEMINI_API_KEY' && item.configured,
  )

  const save = async e => {
    e.preventDefault()
    setLoading(true)
    setSuccess('')
    setError('')
    const pwd = readSmtpPasswordInput()
    const aiKey = readGeminiKeyInput()
    try {
      await api.post('/settings/batch-update/', buildSavePayload())
      await onRefresh()
      await fetchSmtpStatus()
      await fetchAiStatus()
      await fetchLockoutStats()
      if (refreshFeedbackStatus) await refreshFeedbackStatus()
      setForm(f => ({ ...f, GEMINI_API_KEY: '' }))
      if (pwd) {
        setForm(f => ({ ...f, SMTP_PASSWORD: '', GEMINI_API_KEY: '' }))
        if (smtpPasswordRef.current) smtpPasswordRef.current.value = ''
      }
      if (aiKey) {
        setForm(f => ({ ...f, GEMINI_API_KEY: '' }))
        if (geminiKeyRef.current) geminiKeyRef.current.value = ''
      }
      if (pwd && aiKey) {
        const msg = 'Settings saved. SMTP password and Gemini API key are stored securely (fields stay blank).'
        setSuccess(msg)
        toast.success(msg)
      } else if (pwd) {
        const msg = 'Settings saved. SMTP password is stored securely (the field stays blank).'
        setSuccess(msg)
        toast.success(msg)
      } else if (aiKey) {
        const msg = 'Settings saved. Gemini API key is stored securely (the field stays blank).'
        setSuccess(msg)
        toast.success(msg)
      } else {
        setSuccess('Settings updated successfully.')
        toast.success('Settings updated successfully.')
      }
    } catch {
      setError('Failed to update settings.')
      toast.error('Failed to update settings.')
    } finally {
      setLoading(false)
    }
  }

  const saveLockoutSettings = async () => {
    setLockoutLoading(true)
    setSuccess('')
    setError('')
    try {
      await api.post('/settings/batch-update/', {
        AXES_FAILURE_LIMIT: form.AXES_FAILURE_LIMIT,
        AXES_COOLOFF_MINUTES: form.AXES_COOLOFF_MINUTES,
        LOGIN_RATE_LIMIT: form.LOGIN_RATE_LIMIT,
        PASSWORD_MAX_AGE_DAYS: form.PASSWORD_MAX_AGE_DAYS,
      })
      await fetchLockoutStats()
      const msg = 'Account security settings saved and applied. (The login rate limit still requires a server restart.)'
      setSuccess(msg)
      toast.success(msg)
    } catch {
      setError('Failed to save security settings.')
      toast.error('Failed to save security settings.')
    } finally {
      setLockoutLoading(false)
    }
  }

  const resetAllLockouts = async () => {
    const ok = await confirm({
      title: 'Clear all lockouts?',
      message: 'All locked-out users will be able to sign in immediately. Use with caution.',
      confirmLabel: 'Clear All',
      variant: 'warning',
    })
    if (!ok) return
    setResetLoading(true)
    setSuccess('')
    setError('')
    try {
      const res = await api.post('/users/reset-all-lockouts/')
      await fetchLockoutStats()
      const msg = res.data.detail ?? 'All lockouts cleared.'
      setSuccess(msg)
      toast.success(msg)
    } catch (err) {
      const msg = err.response?.data?.detail ?? 'Failed to reset lockouts.'
      setError(msg)
      toast.error(msg)
    } finally {
      setResetLoading(false)
    }
  }

  const toggle = key => setForm(f => ({ ...f, [key]: f[key] === 'true' ? 'false' : 'true' }))

  const SMTP_SETTING_KEYS = [
    'SMTP_HOST', 'SMTP_PORT', 'SMTP_USER', 'SMTP_PASSWORD',
    'SMTP_TLS', 'SMTP_SSL', 'DEFAULT_FROM_EMAIL',
  ]

  const sendTestEmail = async () => {
    const to = testEmailTo.trim()
    if (!to) {
      toast.error('Enter a recipient email address.')
      return
    }
    setTestEmailLoading(true)
    setSuccess('')
    setError('')
    try {
      const pwd = readSmtpPasswordInput()
      if (!pwd) {
        toast.error('Paste your SMTP key in the field above, then send the test.')
        setTestEmailLoading(false)
        return
      }
      const smtpPayload = {}
      SMTP_SETTING_KEYS.forEach(k => { smtpPayload[k] = form[k] ?? '' })
      smtpPayload.SMTP_PASSWORD = pwd
      await api.post('/settings/batch-update/', smtpPayload)
      await fetchSmtpStatus()
      const res = await api.post('/settings/test-email/', { to, smtp_password: pwd })
      if (pwd) {
        setForm(f => ({ ...f, SMTP_PASSWORD: '' }))
        if (smtpPasswordRef.current) smtpPasswordRef.current.value = ''
      }
      const msg = res.data.detail ?? `Test email sent to ${to}.`
      setSuccess(msg)
      toast.success(msg)
    } catch (err) {
      const data = err.response?.data
      let msg = data?.detail ?? 'Failed to send test email.'
      if (data?.smtp && !data.password_configured) {
        msg += ' (No password is stored — re-enter the App Password and send again.)'
      }
      setError(msg)
      toast.error(typeof msg === 'string' ? msg : 'Failed to send test email.')
    } finally {
      setTestEmailLoading(false)
    }
  }

  const saveEmailSchedule = async () => {
    setEmailScheduleLoading(true)
    setError('')
    try {
      const cron =
        emailSchedulePreset === '__custom__'
          ? emailCustomCron.trim()
          : emailSchedulePreset
      const enabled = emailSchedule.enabled && Boolean(cron)
      const res = await api.post('/settings/email-schedule/', {
        cron_expr: cron || emailSchedule.cron_expr || '0 8 * * *',
        enabled,
      })
      setEmailSchedule(res.data)
      toast.success(res.data.detail ?? 'Email schedule saved.')
      setSuccess(res.data.detail ?? 'Email schedule saved.')
    } catch (err) {
      const msg = err.response?.data?.detail ?? 'Failed to save email schedule.'
      setError(msg)
      toast.error(msg)
    } finally {
      setEmailScheduleLoading(false)
    }
  }

  const runEmailDispatchNow = async () => {
    setEmailDispatchLoading(true)
    setError('')
    try {
      const res = await api.post('/settings/run-email-dispatch/')
      const msg = res.data.detail ?? 'Email dispatch finished.'
      setSuccess(msg)
      toast.success(msg)
    } catch (err) {
      const msg = err.response?.data?.detail ?? 'Email dispatch failed.'
      setError(msg)
      toast.error(msg)
    } finally {
      setEmailDispatchLoading(false)
    }
  }

  const runAiKeyTest = async () => {
    setTestAiLoading(true)
    setSuccess('')
    setError('')
    try {
      const aiKey = readGeminiKeyInput()
      if (aiKey) {
        await api.post('/settings/batch-update/', { GEMINI_API_KEY: aiKey })
        setForm(f => ({ ...f, GEMINI_API_KEY: '' }))
        if (geminiKeyRef.current) geminiKeyRef.current.value = ''
      }
      const res = await api.post(
        '/settings/test-ai/',
        aiKey ? { gemini_api_key: aiKey } : {},
      )
      await fetchAiStatus()
      const msg = res.data.detail ?? 'Gemini API key verified.'
      setSuccess(msg)
      toast.success(msg)
    } catch (err) {
      const msg = err.response?.data?.detail ?? 'Gemini API test failed.'
      setError(typeof msg === 'string' ? msg : 'Gemini API test failed.')
      toast.error(typeof msg === 'string' ? msg : 'Gemini API test failed.')
    } finally {
      setTestAiLoading(false)
    }
  }

  return (
    <div className="max-w-3xl">
      <SuccessBanner message={success} onClear={() => setSuccess('')} />
      <ErrorBanner error={error} />
      <form onSubmit={save} className="space-y-8">
        {/* ── Feature Toggles ── */}
        <section className="space-y-4">
          <div className="flex items-center gap-2 text-slate-800 dark:text-slate-200 font-medium border-b pb-2">
            <ToggleRight size={18} className="text-primary-500" />
            <h3>Feature Toggles</h3>
          </div>
          <div className="flex items-center justify-between p-4 rounded-xl border bg-white dark:bg-slate-800/40">
            <div>
              <p className="text-sm font-medium">Enable User Feedback System</p>
              <p className="text-xs text-slate-500">Show floating feedback button and admin management tools.</p>
            </div>
            <button type="button" onClick={() => toggle('ENABLE_USER_FEEDBACK')}>
              {form.ENABLE_USER_FEEDBACK === 'true' ? <ToggleRight size={32} className="text-primary-500" /> : <ToggleLeft size={32} className="text-slate-300" />}
            </button>
          </div>
        </section>

        {/* ── Submission Intake Routes ── */}
        <section className="space-y-4">
          <div className="flex items-center gap-2 text-slate-800 dark:text-slate-200 font-medium border-b pb-2">
            <ToggleRight size={18} className="text-primary-500" />
            <h3>Submission Intake Routes</h3>
          </div>
          <p className="text-xs text-slate-500 -mt-1">
            Choose how submissions enter SCDMS. You can run both routes at once, or disable one.
          </p>
          <div className="flex items-center justify-between p-4 rounded-xl border bg-white dark:bg-slate-800/40">
            <div>
              <p className="text-sm font-medium">Receptionist intake</p>
              <p className="text-xs text-slate-500">Receptionist scans paper submissions, uploads PDFs (auto OCR), and routes them to the responsible unit Manager.</p>
            </div>
            <button type="button" onClick={() => toggle('INTAKE_RECEPTIONIST_ENABLED')}>
              {form.INTAKE_RECEPTIONIST_ENABLED === 'true' ? <ToggleRight size={32} className="text-primary-500" /> : <ToggleLeft size={32} className="text-slate-300" />}
            </button>
          </div>
          <div className="flex items-center justify-between p-4 rounded-xl border bg-white dark:bg-slate-800/40">
            <div>
              <p className="text-sm font-medium">Direct ministry (HR) submission</p>
              <p className="text-xs text-slate-500">Ministry HR drafts the submission, the DG endorses it, and it is submitted directly to PSC. (Secretary travel forms are unaffected.)</p>
            </div>
            <button type="button" onClick={() => toggle('INTAKE_HR_ENABLED')}>
              {form.INTAKE_HR_ENABLED === 'true' ? <ToggleRight size={32} className="text-primary-500" /> : <ToggleLeft size={32} className="text-slate-300" />}
            </button>
          </div>
          <div className="p-4 rounded-xl border bg-white dark:bg-slate-800/40 space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm font-medium">Director-General approval by emailed link</p>
                <p className="text-xs text-slate-500">HR can send a paper to the ministry&apos;s DG, who approves it (or returns it) from an emailed link — no sign-in, no paper signature. Needs exactly one active Head of Agency account with an email per ministry; ministries without one keep the &quot;DG signed on paper&quot; route.</p>
              </div>
              <button type="button" onClick={() => toggle('DG_EMAIL_APPROVAL_ENABLED')}>
                {form.DG_EMAIL_APPROVAL_ENABLED === 'true' ? <ToggleRight size={32} className="text-primary-500" /> : <ToggleLeft size={32} className="text-slate-300" />}
              </button>
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-slate-500">Only for these ministries (codes, comma-separated — leave blank for all)</label>
              <input className="input text-sm" placeholder="e.g. MOH, MIPU" value={form.DG_EMAIL_APPROVAL_MINISTRIES || ''} onChange={e => setForm({ ...form, DG_EMAIL_APPROVAL_MINISTRIES: e.target.value })} />
            </div>
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm font-medium">Require the DG&apos;s session PIN to approve</p>
                <p className="text-xs text-slate-500">Recommended. Stops a forwarded or shared mailbox from approving: the link alone is not enough.</p>
              </div>
              <button type="button" onClick={() => toggle('DG_APPROVAL_REQUIRE_PIN')}>
                {form.DG_APPROVAL_REQUIRE_PIN === 'true' ? <ToggleRight size={32} className="text-primary-500" /> : <ToggleLeft size={32} className="text-slate-300" />}
              </button>
            </div>
          </div>
        </section>

        {/* ── AI Features ── */}
        <section className="space-y-4">
          <div className="flex items-center gap-2 text-slate-800 dark:text-slate-200 font-medium border-b pb-2">
            <ToggleRight size={18} className="text-primary-500" />
            <h3>AI Features</h3>
          </div>

          {/* API key card — always first */}
          <div className="p-4 rounded-xl border bg-white dark:bg-slate-800/40 space-y-2">
            <div className="flex items-center justify-between gap-3">
              <p className="text-sm font-medium">Gemini API key</p>
              {geminiConfigured ? (
                <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-xs font-semibold bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300">
                  <CheckCircle2 size={12} /> Configured
                </span>
              ) : (
                <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-xs font-semibold bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300">
                  <ShieldAlert size={12} /> Not set
                </span>
              )}
            </div>
            <p className="text-xs text-slate-500">
              Powers all AI features (executive briefs, quality score, checklist autofill, etc.). Paste a free key from{' '}
              <code className="text-[11px]">aistudio.google.com/apikey</code>. Stored securely — the field stays blank after saving and the existing key is kept if you leave it empty.
            </p>
            <input
              type="password"
              autoComplete="new-password"
              className="input text-sm w-full"
              title="Gemini API key"
              placeholder={geminiConfigured ? '•••••••••• (leave blank to keep current key)' : 'AIza…'}
              value={form.GEMINI_API_KEY || ''}
              onChange={e => setForm({ ...form, GEMINI_API_KEY: e.target.value })}
            />
          </div>

          {/* Feature toggles — disabled (with explanation) when no API key is set */}
          {!geminiConfigured && (
            <div className="flex items-start gap-2.5 p-3 rounded-lg bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-700/40 text-amber-800 dark:text-amber-300 text-xs">
              <ShieldAlert size={14} className="mt-0.5 shrink-0" />
              <span>AI features are disabled — add a Gemini API key above to enable them.</span>
            </div>
          )}

          <p className="text-xs text-slate-500 -mt-1">
            Turn AI-backed helpers off to conserve API tokens. Disable while quota is exhausted, then re-enable later.
          </p>

          <div className={`flex items-center justify-between p-4 rounded-xl border ${geminiConfigured ? 'bg-white dark:bg-slate-800/40' : 'bg-slate-50 dark:bg-slate-800/20 opacity-50 pointer-events-none'}`}>
            <div>
              <p className="text-sm font-medium">Validate package before submit</p>
              <p className="text-xs text-slate-500">AI completeness check (documents, fields, attachments) required before HR submits or the DG endorses. When off, the check is hidden and submissions/endorsements proceed without it.</p>
            </div>
            <button type="button" onClick={() => toggle('AI_PACKAGE_VALIDATION_ENABLED')} disabled={!geminiConfigured}>
              {form.AI_PACKAGE_VALIDATION_ENABLED === 'true' ? <ToggleRight size={32} className="text-primary-500" /> : <ToggleLeft size={32} className="text-slate-300" />}
            </button>
          </div>
          <div className={`flex items-center justify-between p-4 rounded-xl border ${geminiConfigured ? 'bg-white dark:bg-slate-800/40' : 'bg-slate-50 dark:bg-slate-800/20 opacity-50 pointer-events-none'}`}>
            <div>
              <p className="text-sm font-medium">Auto-fill checklist</p>
              <p className="text-xs text-slate-500">AI suggests which checklist items are present from the uploaded documents during manager/principal review. When off, the "AI autofill" button is hidden and the checklist is filled manually.</p>
            </div>
            <button type="button" onClick={() => toggle('AI_CHECKLIST_AUTOFILL_ENABLED')} disabled={!geminiConfigured}>
              {form.AI_CHECKLIST_AUTOFILL_ENABLED === 'true' ? <ToggleRight size={32} className="text-primary-500" /> : <ToggleLeft size={32} className="text-slate-300" />}
            </button>
          </div>

          <div className="flex items-center justify-between p-4 rounded-xl border bg-white dark:bg-slate-800/40">
            <div>
              <p className="text-sm font-medium">Block AI requests with names SCDMS could not hide</p>
              <p className="text-xs text-slate-500">Before anything is sent to the AI service, people's names and personal details are swapped for neutral tokens. When this is on, a request that still contains what look like names is refused instead of sent, and the officer is told which ones.</p>
            </div>
            <button type="button" onClick={() => toggle('AI_BLOCK_UNMASKED_NAMES')}>
              {form.AI_BLOCK_UNMASKED_NAMES === 'true' ? <ToggleRight size={32} className="text-primary-500" /> : <ToggleLeft size={32} className="text-slate-300" />}
            </button>
          </div>
          <div className="flex items-center justify-between p-4 rounded-xl border bg-white dark:bg-slate-800/40">
            <div>
              <p className="text-sm font-medium">Keep discipline / health / medical cases out of AI</p>
              <p className="text-xs text-slate-500">Papers in Discipline / Compliance, Health Commission or Medical Claim, and anything routed to the Compliance unit, are never sent to the AI service. Turning this off sends them like any other paper &mdash; masked, but a case can still be recognised from what it describes, and once sent it is outside SCDMS.</p>
            </div>
            <button type="button" onClick={() => toggle('AI_BLOCK_SENSITIVE_CASES')}>
              {form.AI_BLOCK_SENSITIVE_CASES === 'true' ? <ToggleRight size={32} className="text-primary-500" /> : <ToggleLeft size={32} className="text-slate-300" />}
            </button>
          </div>
          <div className="flex items-center justify-between p-4 rounded-xl border bg-white dark:bg-slate-800/40">
            <div>
              <p className="text-sm font-medium">Dry run (send nothing)</p>
              <p className="text-xs text-slate-500">AI features run as normal and each request is recorded, but nothing is sent to the AI service and no API key is needed. Use it to show or check exactly what would leave SCDMS. See the <a href="/admin/ai-outbound" className="text-primary-600 underline">AI outbound log</a>.</p>
            </div>
            <button type="button" onClick={() => toggle('AI_DRY_RUN')}>
              {form.AI_DRY_RUN === 'true' ? <ToggleRight size={32} className="text-primary-500" /> : <ToggleLeft size={32} className="text-slate-300" />}
            </button>
          </div>
          <div className="space-y-1.5 p-4 rounded-xl border bg-white dark:bg-slate-800/40">
            <label htmlFor="ai-extra-names" className="text-sm font-medium">Names to mask</label>
            <p className="text-xs text-slate-500">People SCDMS has no record of, whose names must never reach the AI service. One name per line. Names from user accounts and form fields are masked already.</p>
            <textarea
              id="ai-extra-names"
              rows={4}
              className="input w-full font-mono text-sm"
              placeholder={'Kalo Bebe\nRosalie Tabi'}
              value={form.AI_EXTRA_NAMES || ''}
              onChange={e => setForm({ ...form, AI_EXTRA_NAMES: e.target.value })}
            />
          </div>
          <div className="space-y-1.5 p-4 rounded-xl border bg-white dark:bg-slate-800/40">
            <label htmlFor="ai-extra-vocabulary" className="text-sm font-medium">Words that are not names</label>
            <p className="text-xs text-slate-500">Job titles and form labels that read like a person&rsquo;s name on a scanned form, such as &ldquo;Highest Qualification&rdquo;. Listing one here stops it blocking a brief. Do not put these under &ldquo;Names to mask&rdquo;: a masked name&rsquo;s words stop counting as ordinary words everywhere, which blocks other papers and blanks the words out of their briefs. One per line.</p>
            <textarea
              id="ai-extra-vocabulary"
              rows={4}
              className="input w-full font-mono text-sm"
              placeholder={'Highest Qualification\nMessenger Driver'}
              value={form.AI_EXTRA_VOCABULARY || ''}
              onChange={e => setForm({ ...form, AI_EXTRA_VOCABULARY: e.target.value })}
            />
          </div>
        </section>

        {/* ── Two-Factor Authentication ── */}
        <section className="space-y-4">
          <div className="flex items-center gap-2 text-slate-800 dark:text-slate-200 font-medium border-b pb-2">
            <ShieldAlert size={18} className="text-primary-500" />
            <h3>Security & Authentication</h3>
          </div>
          <div className="flex items-center justify-between p-4 rounded-xl border bg-white dark:bg-slate-800/40">
            <div>
              <p className="text-sm font-medium">Enforce Two-Factor Authentication (2FA)</p>
              <p className="text-xs text-slate-500">
                Master switch for authenticator-app (Microsoft/Google Authenticator) login. Off pauses it system-wide —
                no new setup prompts, and the 2FA section is hidden from every user's profile. Existing enrollments
                aren't deleted; they simply resume once this is switched back on.
              </p>
            </div>
            <button type="button" onClick={() => toggle('TWO_FACTOR_REQUIRED')}>
              {form.TWO_FACTOR_REQUIRED === 'true' ? <ToggleRight size={32} className="text-primary-500" /> : <ToggleLeft size={32} className="text-slate-300" />}
            </button>
          </div>
        </section>

        {/* ── Account Lockout & Rate Limiting ── */}
        <section className="space-y-4">
          <div className="flex items-center gap-2 text-slate-800 dark:text-slate-200 font-medium border-b pb-2">
            <Lock size={18} className="text-orange-500" />
            <h3>Account Lockout &amp; Rate Limiting</h3>
            {lockoutStats.locked_accounts > 0 && (
              <span className="ml-auto inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold bg-orange-100 text-orange-700 dark:bg-orange-900/30 dark:text-orange-400">
                <Lock size={11} /> {lockoutStats.locked_accounts} account{lockoutStats.locked_accounts !== 1 ? 's' : ''} currently locked
              </span>
            )}
            {lockoutStats.hard_locked_accounts > 0 && (
              <span className={`${lockoutStats.locked_accounts > 0 ? '' : 'ml-auto'} inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400`}>
                <Lock size={11} /> {lockoutStats.hard_locked_accounts} permanently locked
              </span>
            )}
            {lockoutStats.locked_accounts === 0 && (
              <span className="ml-auto inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-emerald-50 text-emerald-600 dark:bg-emerald-900/20 dark:text-emerald-400">
                <UserCheck size={11} /> No accounts locked
              </span>
            )}
          </div>

          <p className="text-[11px] text-slate-500 dark:text-slate-400 -mt-1">
            After the configured number of failed attempts an account is locked for the duration below.
            A further failed attempt then permanently locks it — only a super administrator can unlock a
            permanently locked account.
          </p>

          <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-slate-600 dark:text-slate-400">
                Max Login Attempts
              </label>
              <input
                type="number"
                min={1}
                max={20}
                className="input text-sm"
                value={form.AXES_FAILURE_LIMIT || ''}
                onChange={e => setForm(f => ({ ...f, AXES_FAILURE_LIMIT: e.target.value }))}
              />
              <p className="text-[11px] text-slate-400">Failures before temporary lock (currently: {lockoutStats.failure_limit})</p>
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-slate-600 dark:text-slate-400">
                Lockout Duration (minutes)
              </label>
              <input
                type="number"
                min={1}
                max={1440}
                step={1}
                className="input text-sm"
                value={form.AXES_COOLOFF_MINUTES || ''}
                onChange={e => setForm(f => ({ ...f, AXES_COOLOFF_MINUTES: e.target.value }))}
              />
              <p className="text-[11px] text-slate-400">Temporary auto-unlock after (currently: {lockoutStats.cooloff_minutes} min)</p>
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-slate-600 dark:text-slate-400">
                Password Expiry (days)
              </label>
              <input
                type="number"
                min={0}
                max={365}
                step={1}
                className="input text-sm"
                value={form.PASSWORD_MAX_AGE_DAYS ?? ''}
                onChange={e => setForm(f => ({ ...f, PASSWORD_MAX_AGE_DAYS: e.target.value }))}
              />
              <p className="text-[11px] text-slate-400">Force a change after N days (0 = never)</p>
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-slate-600 dark:text-slate-400">
                Login Rate Limit
              </label>
              <input
                type="text"
                className="input text-sm font-mono"
                placeholder="e.g. 5/m"
                value={form.LOGIN_RATE_LIMIT || ''}
                onChange={e => setForm(f => ({ ...f, LOGIN_RATE_LIMIT: e.target.value }))}
              />
              <p className="text-[11px] text-slate-400">Per IP (e.g. 5/m, 20/h). Restart required.</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
            {/* Reset all lockouts danger action — superuser only */}
            {isSuperuser && (
              <div className="flex items-start gap-3 p-3 rounded-xl border border-red-200 dark:border-red-900/40 bg-red-50 dark:bg-red-900/10 flex-1 min-w-0">
                <AlertTriangle size={16} className="text-red-500 mt-0.5 flex-shrink-0" />
                <div className="flex-1 min-w-0">
                  <p className="text-xs font-medium text-red-700 dark:text-red-400">Reset All Lockouts</p>
                  <p className="text-[11px] text-red-600/70 dark:text-red-500/70">
                    Immediately unlock every locked-out account, including permanent locks. Use with caution.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={resetAllLockouts}
                  disabled={resetLoading || (lockoutStats.locked_accounts === 0 && lockoutStats.hard_locked_accounts === 0)}
                  className="flex-shrink-0 inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-red-600 hover:bg-red-700 text-white disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                  {resetLoading ? <RefreshCw size={12} className="animate-spin" /> : <UserCheck size={12} />}
                  {resetLoading ? 'Resetting…' : 'Reset All'}
                </button>
              </div>
            )}

            {/* Save security settings button */}
            <button
              type="button"
              onClick={saveLockoutSettings}
              disabled={lockoutLoading}
              className="inline-flex items-center gap-2 py-2 px-5 rounded-lg text-sm font-medium bg-orange-500 hover:bg-orange-600 text-white disabled:opacity-60 transition-colors flex-shrink-0"
            >
              {lockoutLoading ? <RefreshCw size={14} className="animate-spin" /> : <Check size={14} />}
              Save Security Settings
            </button>
          </div>
        </section>

        {/* ── Google Gemini AI ── */}
        <section className="space-y-4">
          <div className="flex items-center gap-2 text-slate-800 dark:text-slate-200 font-medium border-b pb-2">
            <Sparkles size={18} className="text-violet-500" />
            <h3>Google Gemini AI</h3>
            {geminiKeyConfigured && (
              <span className="ml-auto text-[11px] font-medium text-emerald-600 dark:text-emerald-400">
                API key configured
              </span>
            )}
          </div>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Powers executive briefs, quality scores, minute drafting, and other AI features.
            Get a free key at{' '}
            <a href="https://aistudio.google.com/apikey" target="_blank" rel="noreferrer" className="underline">
              aistudio.google.com/apikey
            </a>.
            Admin setting overrides <code className="text-[11px]">GEMINI_API_KEY</code> in{' '}
            <code className="text-[11px]">.env</code>. Celery workers pick up changes without restart.
          </p>
          <div className="space-y-1">
            <label className="text-xs font-medium text-slate-500">Gemini API key</label>
            <input
              ref={geminiKeyRef}
              type="password"
              title="Gemini API key"
              name="gemini_api_key"
              autoComplete="off"
              className="input text-sm font-mono"
              placeholder={
                geminiKeyConfigured
                  ? 'Saved — paste again to change (AIza...)'
                  : 'AIzaSy...'
              }
              value={form.GEMINI_API_KEY || ''}
              onChange={e => setForm({ ...form, GEMINI_API_KEY: e.target.value })}
            />
          </div>
          {(aiStatus.model_haiku || aiStatus.model_sonnet) && (
            <p className="text-[11px] text-slate-400">
              Models: Fast tier <code className="text-[10px]">{aiStatus.model_haiku}</code>
              {' · '}
              Quality tier <code className="text-[10px]">{aiStatus.model_sonnet}</code>
              {aiStatus.source && aiStatus.source !== 'none' ? ` · source: ${aiStatus.source}` : ''}
            </p>
          )}
          <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800/30">
            <p className="text-xs text-slate-500 dark:text-slate-400 mb-3">
              Paste your key, click <strong className="font-medium">Save settings</strong> at the bottom, or use
              Test API to save and verify in one step. The field stays blank after save for security.
            </p>
            <button
              type="button"
              onClick={runAiKeyTest}
              disabled={testAiLoading}
              className="inline-flex items-center gap-2 py-2 px-4 rounded-lg text-sm font-medium border border-violet-500 text-violet-600 dark:text-violet-400 hover:bg-violet-50 dark:hover:bg-violet-900/20 disabled:opacity-60 transition-colors"
            >
              {testAiLoading ? <RefreshCw size={14} className="animate-spin" /> : <Sparkles size={14} />}
              {testAiLoading ? 'Testing…' : 'Test Gemini API'}
            </button>
          </div>
        </section>

        <section className="space-y-4">
          <div className="flex items-center gap-2 text-slate-800 dark:text-slate-200 font-medium border-b pb-2">
            <Mail size={18} className="text-primary-500" />
            <h3>Email Server (SMTP)</h3>
            {smtpPasswordConfigured && (
              <span className="ml-auto text-[11px] font-medium text-emerald-600 dark:text-emerald-400">
                Password saved
              </span>
            )}
          </div>
          {mailGoesNowhere && (
            <p className="text-xs text-red-800 dark:text-red-200 rounded-lg border border-red-200 dark:border-red-800 bg-red-50 dark:bg-red-950/30 px-3 py-2 -mt-2">
              <strong>Email is not being delivered.</strong> The server is set to a mail catcher
              (Mailpit / localhost), which keeps every message and sends none — login codes and
              approval links will not reach anyone. Enter the SMTP details from your mail provider below.
            </p>
          )}
          <p className="text-xs text-slate-500 dark:text-slate-400 -mt-2">
            Production sends through Brevo: host <code className="text-[11px]">smtp-relay.brevo.com</code>,
            port <code className="text-[11px]">587</code>, Use TLS on, SMTP User = your Brevo SMTP login,
            SMTP Password = an SMTP key (Brevo → Settings → SMTP &amp; API). The domain of the From address
            must be authenticated in Brevo first.
          </p>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="space-y-1"><label className="text-xs font-medium text-slate-500">SMTP Host</label><input className="input text-sm" value={form.SMTP_HOST || ''} onChange={e => setForm({...form, SMTP_HOST: e.target.value})} /></div>
            <div className="space-y-1"><label className="text-xs font-medium text-slate-500">SMTP Port</label><input type="number" className="input text-sm" value={form.SMTP_PORT || ''} onChange={e => setForm({...form, SMTP_PORT: e.target.value})} /></div>
            <div className="space-y-1"><label className="text-xs font-medium text-slate-500">SMTP User</label><input className="input text-sm" value={form.SMTP_USER || ''} onChange={e => setForm({...form, SMTP_USER: e.target.value})} /></div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-slate-500">SMTP Password</label>
              <input
                ref={smtpPasswordRef}
                type="password"
                title="SMTP Password"
                name="smtp_password"
                autoComplete="new-password"
                className="input text-sm"
                placeholder={
                  smtpPasswordConfigured
                    ? 'Saved — paste again to change'
                    : 'SMTP password or App Password'
                }
                value={form.SMTP_PASSWORD || ''}
                onChange={e => setForm({...form, SMTP_PASSWORD: e.target.value})}
              />
            </div>
            <div className="space-y-1 md:col-span-2"><label className="text-xs font-medium text-slate-500">Default From Email</label><input className="input text-sm" value={form.DEFAULT_FROM_EMAIL || ''} onChange={e => setForm({...form, DEFAULT_FROM_EMAIL: e.target.value})} /></div>
          </div>
          <div className="flex gap-6">
             <div className="flex items-center gap-2"><button type="button" onClick={() => toggle('SMTP_TLS')}>{form.SMTP_TLS === 'true' ? <ToggleRight size={24} className="text-emerald-500" /> : <ToggleLeft size={24} className="text-slate-300" />}</button><span className="text-xs">Use TLS</span></div>
             <div className="flex items-center gap-2"><button type="button" onClick={() => toggle('SMTP_SSL')}>{form.SMTP_SSL === 'true' ? <ToggleRight size={24} className="text-emerald-500" /> : <ToggleLeft size={24} className="text-slate-300" />}</button><span className="text-xs">Use SSL</span></div>
          </div>
          <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800/30 space-y-3">
            <p className="text-xs text-slate-500 dark:text-slate-400">
              The password field stays blank after save for security. When{' '}
              <strong className="font-medium">Password saved</strong> appears above, the server has your
              credential. Brevo: the password is an SMTP key, not your account password or an API key.
              Once a password is saved here, these settings override any{' '}
              <code className="text-[11px]">SMTP_*</code> variables in <code className="text-[11px]">.env</code>.
            </p>
            <div className="flex flex-col sm:flex-row gap-3 sm:items-end">
              <div className="flex-1 space-y-1">
                <label className="text-xs font-medium text-slate-500">Test recipient</label>
                <input
                  type="email"
                  className="input text-sm"
                  placeholder="you@example.com"
                  value={testEmailTo}
                  onChange={e => setTestEmailTo(e.target.value)}
                />
              </div>
              <button
                type="button"
                onClick={sendTestEmail}
                disabled={testEmailLoading}
                className="inline-flex items-center justify-center gap-2 py-2 px-4 rounded-lg text-sm font-medium border border-primary-500 text-primary-600 dark:text-primary-400 hover:bg-primary-50 dark:hover:bg-primary-900/20 disabled:opacity-60 transition-colors sm:flex-shrink-0"
              >
                {testEmailLoading ? <RefreshCw size={14} className="animate-spin" /> : <Mail size={14} />}
                {testEmailLoading ? 'Sending…' : 'Send test email'}
              </button>
            </div>
            <p className="text-[11px] text-slate-400">
              Paste the SMTP key above before each test (it is not shown after save).
            </p>
          </div>
        </section>

        {/* ── Scheduled email dispatch ── */}
        <section className="space-y-4">
          <div className="flex items-center gap-2 text-slate-800 dark:text-slate-200 font-medium border-b pb-2">
            <Clock size={18} className="text-primary-500" />
            <h3>Scheduled email dispatch</h3>
          </div>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Sends queued notification emails (channel Email or Both) using Django SMTP and your
            settings above. Requires <strong className="font-medium">scdms-celery-beat</strong> and{' '}
            <strong className="font-medium">scdms-celery-worker</strong> on Render.
          </p>
          <div className="flex items-center justify-between p-4 rounded-xl border bg-white dark:bg-slate-800/40">
            <div>
              <p className="text-sm font-medium">Enable scheduled dispatch</p>
              <p className="text-xs text-slate-500">
                {emailSchedule.next_run
                  ? `Next run (approx.): ${new Date(emailSchedule.next_run).toLocaleString()}`
                  : 'No upcoming run — choose a schedule or run manually.'}
              </p>
            </div>
            <button
              type="button"
              onClick={() => {
                const next = !emailSchedule.enabled
                setEmailSchedule(s => ({ ...s, enabled: next }))
                if (!next) setEmailSchedulePreset('')
              }}
            >
              {emailSchedule.enabled ? (
                <ToggleRight size={32} className="text-emerald-500" />
              ) : (
                <ToggleLeft size={32} className="text-slate-300" />
              )}
            </button>
          </div>
          <div className="grid sm:grid-cols-2 gap-4">
            <div className="space-y-1">
              <label className="text-xs font-medium text-slate-500">Schedule</label>
              <select
                className="input text-sm"
                value={emailSchedulePreset}
                onChange={e => setEmailSchedulePreset(e.target.value)}
                disabled={!emailSchedule.enabled}
              >
                {SCHEDULE_PRESETS.map(p => (
                  <option key={p.label} value={p.value}>{p.label}</option>
                ))}
              </select>
            </div>
            {emailSchedulePreset === '__custom__' && (
              <div className="space-y-1">
                <label className="text-xs font-medium text-slate-500">Custom cron (5 fields)</label>
                <input
                  className="input text-sm font-mono"
                  placeholder="0 8 * * *"
                  value={emailCustomCron}
                  onChange={e => setEmailCustomCron(e.target.value)}
                  disabled={!emailSchedule.enabled}
                />
              </div>
            )}
          </div>
          <div className="flex flex-wrap gap-3">
            <button
              type="button"
              onClick={saveEmailSchedule}
              disabled={emailScheduleLoading}
              className="inline-flex items-center gap-2 py-2 px-4 rounded-lg text-sm font-medium bg-primary-600 text-white hover:bg-primary-700 disabled:opacity-60"
            >
              {emailScheduleLoading ? <RefreshCw size={14} className="animate-spin" /> : <Check size={14} />}
              Save email schedule
            </button>
            <button
              type="button"
              onClick={runEmailDispatchNow}
              disabled={emailDispatchLoading}
              className="inline-flex items-center gap-2 py-2 px-4 rounded-lg text-sm font-medium border border-slate-300 dark:border-slate-600 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-60"
            >
              {emailDispatchLoading ? <RefreshCw size={14} className="animate-spin" /> : <Mail size={14} />}
              Run dispatch now
            </button>
          </div>
        </section>

        {/* ── Password Policy ── */}
        <section className="space-y-4">
          <div className="flex items-center gap-2 text-slate-800 dark:text-slate-200 font-medium border-b pb-2">
            <KeySquare size={18} className="text-violet-500" />
            <h3>Password Policy</h3>
          </div>

          <div className="grid sm:grid-cols-2 gap-4">
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-slate-600 dark:text-slate-400">Minimum Length</label>
              <input
                type="number" min={6} max={64} className="input text-sm"
                value={form.PASSWORD_MIN_LENGTH || '8'}
                onChange={e => setForm(f => ({ ...f, PASSWORD_MIN_LENGTH: e.target.value }))}
              />
              <p className="text-[11px] text-slate-400">Characters required (minimum 6).</p>
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-slate-600 dark:text-slate-400">Password History</label>
              <input
                type="number" min={0} max={24} className="input text-sm"
                value={form.PASSWORD_HISTORY_COUNT || '5'}
                onChange={e => setForm(f => ({ ...f, PASSWORD_HISTORY_COUNT: e.target.value }))}
              />
              <p className="text-[11px] text-slate-400">Prevent reuse of last N passwords (0 = disabled).</p>
            </div>
          </div>

          <div className="grid sm:grid-cols-2 gap-3">
            {[
              { key: 'PASSWORD_REQUIRE_UPPERCASE', label: 'Require uppercase letter', sub: 'At least one A–Z' },
              { key: 'PASSWORD_REQUIRE_LOWERCASE', label: 'Require lowercase letter', sub: 'At least one a–z' },
              { key: 'PASSWORD_REQUIRE_DIGITS',    label: 'Require digit',           sub: 'At least one 0–9' },
              { key: 'PASSWORD_REQUIRE_SPECIAL',   label: 'Require special character', sub: '!@#$%^&* etc.' },
            ].map(({ key, label, sub }) => (
              <div key={key} className="flex items-center justify-between p-3 rounded-xl border bg-white dark:bg-slate-800/40">
                <div>
                  <p className="text-sm font-medium">{label}</p>
                  <p className="text-xs text-slate-500">{sub}</p>
                </div>
                <button type="button" onClick={() => toggle(key)}>
                  {form[key] === 'true'
                    ? <ToggleRight size={28} className="text-violet-500" />
                    : <ToggleLeft  size={28} className="text-slate-300" />}
                </button>
              </div>
            ))}
          </div>
        </section>

        <div className="flex justify-end pt-4">
          <button type="submit" disabled={loading} className="btn-primary py-2.5 px-8 flex items-center gap-2">
            {loading ? <RefreshCw size={16} className="animate-spin" /> : <Check size={16} />} Save Changes
          </button>
        </div>
      </form>
    </div>
  )
}

function formatBytes(kb) {
  if (kb >= 1024) return `${(kb / 1024).toFixed(1)} MB`
  return `${kb} KB`
}

export function BackupTab() {
  const toast = useToast()
  const confirm = useConfirm()
  const [searchParams, setSearchParams] = useSearchParams()
  const [backups, setBackups] = useState([])
  const [schedule, setSchedule] = useState({ cron_expr: '', retention_days: '30', next_run: null })
  const [cloudStatus, setCloudStatus] = useState({ connected: false })
  const [connecting, setConnecting] = useState(false)
  const [disconnecting, setDisconnecting] = useState(false)
  const [pushingFile, setPushingFile] = useState(null)
  const [onedriveBusy, setOnedriveBusy] = useState(false)
  const [loading, setLoading] = useState(false)
  const [backingUp, setBackingUp] = useState(false)
  const [scheduleLoading, setScheduleLoading] = useState(false)
  const [restoring, setRestoring] = useState(false)
  const [success, setSuccess] = useState('')
  const [error, setError] = useState('')
  const [confirmRestore, setConfirmRestore] = useState(null)
  const [restoreFile, setRestoreFile] = useState(null)
  const [backupGroups, setBackupGroups] = useState([])
  const [chosenGroups, setChosenGroups] = useState([])
  const [restorePreview, setRestorePreview] = useState(null)
  const [schedulePreset, setSchedulePreset] = useState('')
  const [customCron, setCustomCron] = useState('')
  const [retentionDays, setRetentionDays] = useState('30')
  const fileInputRef = useRef(null)

  const fetchAll = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const [bRes, sRes, cRes] = await Promise.allSettled([
        api.get('/backup/'),
        api.get('/backup/schedule/'),
        api.get('/backup/cloud/status/'),
      ])
      if (bRes.status === 'fulfilled') setBackups(bRes.value.data)
      if (sRes.status === 'fulfilled') {
        const s = sRes.value.data
        setSchedule(s)
        setRetentionDays(s.retention_days || '30')
        const preset = SCHEDULE_PRESETS.find(p => p.value === s.cron_expr && p.value !== '__custom__')
        setSchedulePreset(preset ? preset.value : (s.cron_expr ? '__custom__' : ''))
        setCustomCron(s.cron_expr || '')
      }
      if (cRes.status === 'fulfilled') setCloudStatus(cRes.value.data)
    } catch {
      setError('Failed to load backup data.')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { fetchAll() }, [fetchAll])

  // The selectable backup groups; everything is ticked by default (= a full backup).
  useEffect(() => {
    api.get('/backup/groups/').then(r => {
      setBackupGroups(r.data)
      setChosenGroups(r.data.map(g => g.key))
    }).catch(() => { /* manual backup still works as a full backup */ })
  }, [])

  // What a backup contains, shown in the restore confirmation before anything is restored.
  useEffect(() => {
    if (!confirmRestore) { setRestorePreview(null); return }
    setRestorePreview(null)
    let cancelled = false
    let req
    if (confirmRestore === '__upload__') {
      if (!restoreFile) return
      const fd = new FormData()
      fd.append('file', restoreFile)
      req = api.post('/backup/inspect/', fd, { headers: { 'Content-Type': 'multipart/form-data' } })
    } else {
      req = api.post('/backup/inspect/', { filename: confirmRestore })
    }
    req.then(r => { if (!cancelled) setRestorePreview(r.data) }).catch(() => {})
    return () => { cancelled = true }
  }, [confirmRestore, restoreFile])

  // Landed back here after the Google consent redirect — see
  // BackupViewSet.cloud_callback, which appends ?gdrive=connected|error.
  useEffect(() => {
    const gdrive = searchParams.get('gdrive')
    if (!gdrive) return
    if (gdrive === 'connected') {
      toast.success('Connected to Google Drive.')
      fetchAll()
    } else {
      toast.error('Could not connect to Google Drive — please try again.')
    }
    const next = new URLSearchParams(searchParams)
    next.delete('gdrive')
    setSearchParams(next, { replace: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams])

  // Same for the Microsoft sign-in redirect (BackupViewSet.onedrive_callback).
  useEffect(() => {
    const result = searchParams.get('onedrive')
    if (!result) return
    if (result === 'connected') {
      toast.success('Connected to Microsoft 365 OneDrive.')
      fetchAll()
    } else {
      toast.error('Could not connect to OneDrive — please try again.')
    }
    const next = new URLSearchParams(searchParams)
    next.delete('onedrive')
    setSearchParams(next, { replace: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams])

  const connectGoogleDrive = async () => {
    setConnecting(true)
    try {
      const { data } = await api.get('/backup/cloud/connect/')
      window.location.href = data.auth_url
    } catch (err) {
      toast.error(err.response?.data?.detail ?? 'Could not start Google Drive connection.')
      setConnecting(false)
    }
  }

  const disconnectGoogleDrive = async () => {
    const ok = await confirm({
      title: 'Disconnect Google Drive?',
      message: `Backups will stop pushing to "${cloudStatus.connected_email}". A new admin can reconnect their own account any time from here.`,
      confirmLabel: 'Disconnect',
      variant: 'danger',
    })
    if (!ok) return
    setDisconnecting(true)
    try {
      await api.post('/backup/cloud/disconnect/')
      toast.success('Disconnected from Google Drive.')
      await fetchAll()
    } catch (err) {
      toast.error(err.response?.data?.detail ?? 'Disconnect failed.')
    } finally {
      setDisconnecting(false)
    }
  }

  const onedrive = cloudStatus.onedrive ?? { connected: false }
  const cloudTargets = [
    onedrive.connected && onedrive.status === 'connected' ? 'OneDrive' : null,
    cloudStatus.connected && cloudStatus.status === 'connected' ? 'Google Drive' : null,
  ].filter(Boolean)

  const connectOnedrive = async () => {
    setOnedriveBusy(true)
    try {
      const { data } = await api.get('/backup/cloud/onedrive/connect/')
      window.location.href = data.auth_url
    } catch (err) {
      toast.error(err.response?.data?.detail ?? 'Could not start the OneDrive connection.')
      setOnedriveBusy(false)
    }
  }

  const disconnectOnedrive = async () => {
    const ok = await confirm({
      title: 'Disconnect OneDrive?',
      message: `Backups will stop pushing to "${onedrive.connected_email}". The files already in OneDrive stay there.`,
      confirmLabel: 'Disconnect',
      variant: 'danger',
    })
    if (!ok) return
    setOnedriveBusy(true)
    try {
      await api.post('/backup/cloud/onedrive/disconnect/')
      toast.success('Disconnected from OneDrive.')
      await fetchAll()
    } catch (err) {
      toast.error(err.response?.data?.detail ?? 'Disconnect failed.')
    } finally {
      setOnedriveBusy(false)
    }
  }

  const pushToCloud = async filename => {
    setPushingFile(filename)
    try {
      await api.post('/backup/cloud/push/', { filename })
      toast.success(`Cloud push queued for ${filename}.`)
    } catch (err) {
      toast.error(err.response?.data?.detail ?? 'Push failed.')
    } finally {
      setPushingFile(null)
    }
  }

  const runBackup = async () => {
    setBackingUp(true)
    setSuccess('')
    setError('')
    try {
      const everything = backupGroups.length === 0
        || effectiveGroups(backupGroups, chosenGroups).length === backupGroups.length
      await api.post('/backup/', everything ? {} : { groups: chosenGroups })
      const what = everything ? 'Backup created successfully.' : 'Partial backup created successfully.'
      setSuccess(what)
      toast.success(what)
      await fetchAll()
    } catch (err) {
      const msg = err.response?.data?.detail ?? 'Backup failed.'
      setError(msg)
      toast.error(msg)
    } finally {
      setBackingUp(false)
    }
  }

  const downloadBackup = filename => {
    fetch(`/api/backup/download/?filename=${encodeURIComponent(filename)}`, {
      credentials: 'same-origin',
    })
      .then(res => {
        if (!res.ok) throw new Error('Download failed')
        return res.blob()
      })
      .then(blob => {
        const url = URL.createObjectURL(blob)
        const a = document.createElement('a')
        a.href = url
        a.setAttribute('download', filename)
        document.body.appendChild(a)
        a.click()
        document.body.removeChild(a)
        URL.revokeObjectURL(url)
      })
      .catch(() => setError('Download failed.'))
  }

  const deleteBackup = async filename => {
    const ok = await confirm({
      title: 'Delete backup?',
      message: `"${filename}" will be permanently removed from the server.`,
      confirmLabel: 'Delete',
      variant: 'danger',
    })
    if (!ok) return
    try {
      await api.post('/backup/delete-file/', { filename })
      setSuccess(`Deleted ${filename}.`)
      toast.success(`Backup "${filename}" deleted.`)
      await fetchAll()
    } catch {
      toast.error('Delete failed.')
      setError('Delete failed.')
    }
  }

  const handleRestoreFromFile = async () => {
    if (!restoreFile) return
    setRestoring(true)
    setError('')
    setSuccess('')
    const fd = new FormData()
    fd.append('file', restoreFile)
    fd.append('confirm', 'RESTORE')
    try {
      await api.post('/backup/restore/', fd, { headers: { 'Content-Type': 'multipart/form-data' } })
      setSuccess('Database restored successfully from uploaded file.')
      toast.success('Database restored from uploaded file.')
      setRestoreFile(null)
      setConfirmRestore(null)
      if (fileInputRef.current) fileInputRef.current.value = ''
    } catch (err) {
      const msg = err.response?.data?.detail ?? 'Restore failed.'
      setError(msg)
      toast.error(msg)
    } finally {
      setRestoring(false)
    }
  }

  const handleRestoreFromStored = async filename => {
    setRestoring(true)
    setError('')
    setSuccess('')
    try {
      await api.post('/backup/restore/', { filename, confirm: 'RESTORE' })
      setSuccess(`Database restored from ${filename}.`)
      toast.success(`Database restored from ${filename}.`)
      setConfirmRestore(null)
    } catch (err) {
      const msg = err.response?.data?.detail ?? 'Restore failed.'
      setError(msg)
      toast.error(msg)
    } finally {
      setRestoring(false)
    }
  }

  const saveSchedule = async () => {
    const cron = schedulePreset === '__custom__' ? customCron.trim() : schedulePreset
    setScheduleLoading(true)
    setError('')
    setSuccess('')
    try {
      const res = await api.post('/backup/schedule/', { cron_expr: cron, retention_days: retentionDays })
      setSchedule(res.data)
      const msg = cron
        ? `Schedule saved. Next run: ${res.data.next_run ? new Date(res.data.next_run).toLocaleString() : '—'}`
        : 'Scheduled backups disabled.'
      setSuccess(msg)
      toast.success(msg)
    } catch (err) {
      const msg = err.response?.data?.detail ?? 'Failed to save schedule.'
      setError(msg)
      toast.error(msg)
    } finally {
      setScheduleLoading(false)
    }
  }

  const activeCron = schedulePreset === '__custom__' ? customCron : schedulePreset

  return (
    <div className="space-y-6 max-w-4xl">
      <SuccessBanner message={success} onClear={() => setSuccess('')} />
      <ErrorBanner error={error} />

      {/* ── Run backup now ── */}
      <div className="card p-5 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 mb-1">
              <Archive size={18} className="text-primary-500" />
              <h3 className="font-semibold text-slate-800 dark:text-slate-200">Manual Backup</h3>
            </div>
            <p className="text-sm text-slate-500 dark:text-slate-400">
              Choose what to back up and create the file right now. It can be downloaded and
              stored off-site. Scheduled backups always cover everything.
            </p>
          </div>
          <button
            type="button"
            onClick={runBackup}
            disabled={backingUp || (backupGroups.length > 0 && chosenGroups.length === 0)}
            className="btn-gradient py-2.5 px-5 text-sm whitespace-nowrap inline-flex items-center gap-2 disabled:opacity-60"
          >
            {backingUp ? <RefreshCw size={15} className="animate-spin" /> : <Archive size={15} />}
            {backingUp ? 'Creating backup…' : 'Run Backup Now'}
          </button>
        </div>
        {backupGroups.length > 0 && (
          <BackupGroupPicker
            groups={backupGroups}
            chosen={chosenGroups}
            onChange={setChosenGroups}
            disabled={backingUp}
          />
        )}
      </div>

      {/* ── Scheduled backups ── */}
      <div className="card p-5 space-y-4">
        <div className="flex items-center gap-2 mb-1">
          <Calendar size={18} className="text-primary-500" />
          <h3 className="font-semibold text-slate-800 dark:text-slate-200">Scheduled Backups</h3>
          {schedule.next_run && activeCron && (
            <span className="ml-auto text-xs text-slate-400 flex items-center gap-1">
              <Clock size={12} /> Next: {new Date(schedule.next_run).toLocaleString()}
            </span>
          )}
        </div>
        <div className="grid sm:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs font-medium text-slate-600 dark:text-slate-400 mb-1.5">Backup Frequency</label>
            <select
              className="input text-sm"
              value={schedulePreset}
              onChange={e => {
                setSchedulePreset(e.target.value)
                if (e.target.value !== '__custom__') setCustomCron(e.target.value)
              }}
            >
              {SCHEDULE_PRESETS.map(p => (
                <option key={p.value} value={p.value}>{p.label}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-600 dark:text-slate-400 mb-1.5">
              Retention Period (days)
            </label>
            <input
              type="number"
              min={1}
              max={365}
              className="input text-sm"
              value={retentionDays}
              onChange={e => setRetentionDays(e.target.value)}
            />
          </div>
        </div>
        {schedulePreset === '__custom__' && (
          <div>
            <label className="block text-xs font-medium text-slate-600 dark:text-slate-400 mb-1.5">
              Custom Cron Expression <span className="text-slate-400">(min hour day month weekday)</span>
            </label>
            <input
              className="input text-sm font-mono"
              placeholder="e.g.  0 2 * * *  =  every day at 2:00 AM"
              value={customCron}
              onChange={e => setCustomCron(e.target.value)}
            />
            <p className="text-xs text-slate-400 mt-1">
              Fields: minute (0–59) · hour (0–23) · day of month (1–31) · month (1–12) · weekday (0=Sun…6=Sat)
            </p>
          </div>
        )}
        <div className="flex justify-end">
          <button
            type="button"
            onClick={saveSchedule}
            disabled={scheduleLoading}
            className="btn-primary py-2 px-5 text-sm inline-flex items-center gap-2 disabled:opacity-60"
          >
            {scheduleLoading ? <RefreshCw size={14} className="animate-spin" /> : <Check size={14} />}
            Save Schedule
          </button>
        </div>
      </div>

      {/* ── Cloud backup destination (Microsoft 365 OneDrive) ── */}
      <div className="card p-5 space-y-3">
        <div className="flex items-center gap-2 mb-1">
          <Cloud size={18} className="text-blue-600" />
          <h3 className="font-semibold text-slate-800 dark:text-slate-200">Cloud Backup — Microsoft 365 OneDrive</h3>
        </div>
        {!onedrive.connected ? (
          <>
            <p className="text-sm text-slate-500 dark:text-slate-400">
              Every backup, manual or scheduled, is encrypted on this server and copied to a &quot;SCDMS Backups&quot;
              folder in a government Microsoft 365 account&apos;s OneDrive. Sign in with the dedicated backup account,
              not your own.
            </p>
            <button
              type="button"
              onClick={connectOnedrive}
              disabled={onedriveBusy || cloudStatus.onedrive_configured === false}
              className="btn-gradient py-2 px-4 text-sm inline-flex items-center gap-2 disabled:opacity-60"
            >
              {onedriveBusy ? <RefreshCw size={14} className="animate-spin" /> : <UploadCloud size={14} />}
              Connect OneDrive
            </button>
          </>
        ) : (
          <>
            {onedrive.status === 'needs_reconnect' && (
              <div className="flex items-start gap-2 rounded border border-amber-200 bg-amber-50 px-3 py-2.5 dark:border-amber-700/40 dark:bg-amber-900/10">
                <AlertTriangle size={15} className="text-amber-600 dark:text-amber-400 mt-0.5 flex-shrink-0" />
                <p className="text-xs text-amber-700 dark:text-amber-300">
                  The connection to OneDrive needs to be redone — {onedrive.last_push_error || 'the last push failed to authenticate.'} Disconnect and connect again.
                </p>
              </div>
            )}
            {onedrive.status === 'connected' && onedrive.last_push_error && (
              <div className="flex items-start gap-2 rounded border border-slate-200 bg-slate-50 px-3 py-2.5 dark:border-slate-700/40 dark:bg-slate-800/40">
                <AlertTriangle size={15} className="text-slate-400 dark:text-slate-500 mt-0.5 flex-shrink-0" />
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Most recent push attempt failed — {onedrive.last_push_error} It will retry automatically
                  (a scheduled catch-up runs daily at noon for anything still unsynced).
                </p>
              </div>
            )}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div className="min-w-0">
                <p className="text-sm text-slate-700 dark:text-slate-300">
                  Connected as <span className="font-medium">{onedrive.connected_email}</span>
                </p>
                <p className="text-xs text-slate-400 mt-0.5">
                  {onedrive.last_pushed_at ? `Last pushed ${new Date(onedrive.last_pushed_at).toLocaleString()}` : 'No backup pushed yet.'}
                </p>
              </div>
              <button type="button" onClick={disconnectOnedrive} disabled={onedriveBusy} className="btn-outline py-1.5 px-4 text-xs disabled:opacity-60 flex-shrink-0">
                {onedriveBusy ? 'Working…' : 'Disconnect'}
              </button>
            </div>
          </>
        )}
      </div>

      {/* ── Cloud backup destination (Google Drive) ── */}
      <div className="card p-5 space-y-3">
        <div className="flex items-center gap-2 mb-1">
          <Cloud size={18} className="text-sky-500" />
          <h3 className="font-semibold text-slate-800 dark:text-slate-200">Cloud Backup — Google Drive</h3>
        </div>
        {!cloudStatus.connected ? (
          <>
            <p className="text-sm text-slate-500 dark:text-slate-400">
              Connect a Google account so every backup — manual or scheduled — pushes to its
              Google Drive automatically. Tied to whichever admin connects it; if they leave, the next
              admin can reconnect their own account here with no setup needed.
            </p>
            {cloudStatus.google_configured === false && (
              <p className="text-xs text-amber-700 dark:text-amber-300">
                Google Drive is not set up on this server (no Google client ID is configured), so it cannot be connected. Use OneDrive above.
              </p>
            )}
            <button
              type="button"
              onClick={connectGoogleDrive}
              disabled={connecting || cloudStatus.google_configured === false}
              className="btn-gradient py-2 px-4 text-sm inline-flex items-center gap-2 disabled:opacity-60"
            >
              {connecting ? <RefreshCw size={14} className="animate-spin" /> : <UploadCloud size={14} />}
              Connect Google Drive
            </button>
          </>
        ) : (
          <>
            {cloudStatus.status === 'needs_reconnect' && (
              <div className="flex items-start gap-2 rounded border border-amber-200 bg-amber-50 px-3 py-2.5 dark:border-amber-700/40 dark:bg-amber-900/10">
                <AlertTriangle size={15} className="text-amber-600 dark:text-amber-400 mt-0.5 flex-shrink-0" />
                <p className="text-xs text-amber-700 dark:text-amber-300">
                  The connection to Google Drive needs to be redone — {cloudStatus.last_push_error || 'the last push failed to authenticate.'} Reconnect below.
                </p>
              </div>
            )}
            {cloudStatus.status === 'connected' && cloudStatus.last_push_error && (
              <div className="flex items-start gap-2 rounded border border-slate-200 bg-slate-50 px-3 py-2.5 dark:border-slate-700/40 dark:bg-slate-800/40">
                <AlertTriangle size={15} className="text-slate-400 dark:text-slate-500 mt-0.5 flex-shrink-0" />
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Most recent push attempt failed — {cloudStatus.last_push_error} It will retry automatically
                  (a scheduled catch-up runs daily at noon for anything still unsynced).
                </p>
              </div>
            )}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div className="min-w-0">
                <p className="text-sm text-slate-700 dark:text-slate-300">
                  Connected as <span className="font-medium">{cloudStatus.connected_email}</span>
                </p>
                <p className="text-xs text-slate-400 mt-0.5">
                  {cloudStatus.last_pushed_at
                    ? `Last pushed ${new Date(cloudStatus.last_pushed_at).toLocaleString()}`
                    : 'No backup pushed yet.'}
                </p>
              </div>
              <div className="flex items-center gap-2 flex-shrink-0">
                {cloudStatus.status === 'needs_reconnect' && (
                  <button
                    type="button"
                    onClick={connectGoogleDrive}
                    disabled={connecting}
                    className="btn-gradient py-1.5 px-4 text-xs inline-flex items-center gap-1.5 disabled:opacity-60"
                  >
                    {connecting ? <RefreshCw size={13} className="animate-spin" /> : <UploadCloud size={13} />}
                    Reconnect
                  </button>
                )}
                <button
                  type="button"
                  onClick={disconnectGoogleDrive}
                  disabled={disconnecting}
                  className="btn-outline py-1.5 px-4 text-xs disabled:opacity-60"
                >
                  {disconnecting ? 'Disconnecting…' : 'Disconnect'}
                </button>
              </div>
            </div>
          </>
        )}
      </div>

      {/* ── Restore from upload ── */}
      <div className="card p-5 space-y-3">
        <div className="flex items-center gap-2 mb-1">
          <Upload size={18} className="text-amber-500" />
          <h3 className="font-semibold text-slate-800 dark:text-slate-200">Restore from File</h3>
        </div>
        <div className="flex items-start gap-2 rounded border border-amber-200 bg-amber-50 px-3 py-2.5 dark:border-amber-700/40 dark:bg-amber-900/10">
          <AlertTriangle size={15} className="text-amber-600 dark:text-amber-400 mt-0.5 flex-shrink-0" />
          <p className="text-xs text-amber-700 dark:text-amber-300">
            Restoring will <strong>overwrite all existing data</strong> with the contents of the backup.
            This action cannot be undone. Ensure all users are logged out before proceeding.
          </p>
        </div>
        <div className="flex flex-col sm:flex-row gap-3 items-start">
          <input
            ref={fileInputRef}
            type="file"
            accept=".zip,.json"
            className="block text-sm text-slate-600 dark:text-slate-400 file:mr-3 file:py-2 file:px-4 file:rounded-lg file:border-0 file:text-sm file:font-medium file:bg-primary-50 file:text-primary-700 hover:file:bg-primary-100 dark:file:bg-primary-900/20 dark:file:text-primary-300"
            onChange={e => setRestoreFile(e.target.files[0] || null)}
          />
          <button
            type="button"
            disabled={!restoreFile || restoring}
            onClick={() => setConfirmRestore('__upload__')}
            className="btn-outline border-amber-400 text-amber-700 dark:text-amber-300 hover:bg-amber-50 dark:hover:bg-amber-900/20 py-2 px-4 text-sm whitespace-nowrap inline-flex items-center gap-2 disabled:opacity-40"
          >
            {restoring ? <RefreshCw size={14} className="animate-spin" /> : <Upload size={14} />}
            Restore from Upload
          </button>
        </div>
      </div>

      {/* ── Backup list ── */}
      <div className="card p-0 overflow-hidden">
        <div className="flex items-center justify-between px-5 py-4 border-b border-slate-100 dark:border-slate-800">
          <div className="flex items-center gap-2">
            <HardDrive size={16} className="text-slate-400" />
            <span className="font-semibold text-slate-800 dark:text-slate-200 text-sm">
              Stored Backups ({backups.length})
            </span>
          </div>
          <button type="button" onClick={fetchAll} disabled={loading} className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400">
            <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
          </button>
        </div>

        {backups.length === 0 ? (
          <p className="text-center py-10 text-slate-400 text-sm">
            No backups yet. Run a manual backup or configure a schedule above.
          </p>
        ) : (
          <div className="divide-y divide-slate-100 dark:divide-slate-800">
            {backups.map(b => (
              <div key={b.filename} className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 px-5 py-3.5 hover:bg-slate-50 dark:hover:bg-slate-800/40 transition-colors">
                <div className="min-w-0">
                  <p className="text-sm font-medium text-slate-700 dark:text-slate-300 font-mono truncate">{b.filename}</p>
                  {b.kind === 'partial' && (
                    <p className="text-xs text-amber-700 dark:text-amber-300 mt-0.5">
                      Partial: {b.groups.map(k => backupGroups.find(g => g.key === k)?.label ?? k).join(', ')}
                    </p>
                  )}
                  <p className="text-xs text-slate-400 mt-0.5">
                    {new Date(b.created_at).toLocaleString()} · {formatBytes(b.size_kb)}
                  </p>
                  {b.cloud_pushed_at && (
                    <p className="text-xs text-emerald-600 dark:text-emerald-400 mt-0.5 flex items-center gap-1">
                      <Check size={12} /> Synced to cloud · {new Date(b.cloud_pushed_at).toLocaleString()}
                    </p>
                  )}
                </div>
                <div className="flex items-center gap-2 flex-shrink-0">
                  <button
                    type="button"
                    onClick={() => downloadBackup(b.filename)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                  >
                    <Download size={13} /> Download
                  </button>
                  {cloudTargets.length > 0 && (
                    <button
                      type="button"
                      onClick={() => pushToCloud(b.filename)}
                      disabled={pushingFile === b.filename}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-sky-200 dark:border-sky-700/40 text-xs font-medium text-sky-700 dark:text-sky-400 hover:bg-sky-50 dark:hover:bg-sky-900/20 transition-colors disabled:opacity-50"
                      title={`Push to ${cloudTargets.join(' and ')}`}
                    >
                      {pushingFile === b.filename ? <RefreshCw size={13} className="animate-spin" /> : <UploadCloud size={13} />}
                      {cloudTargets.length === 1 ? cloudTargets[0] : 'Cloud'}
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setConfirmRestore(b.filename)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-amber-300 dark:border-amber-700/40 text-xs font-medium text-amber-700 dark:text-amber-400 hover:bg-amber-50 dark:hover:bg-amber-900/20 transition-colors"
                  >
                    <Upload size={13} /> Restore
                  </button>
                  <button
                    type="button"
                    onClick={() => deleteBackup(b.filename)}
                    className="p-1.5 rounded-lg text-slate-400 hover:text-red-500 hover:bg-red-50 dark:hover:bg-red-900/20 transition-colors"
                    title="Delete backup"
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* ── Restore confirmation modal ── */}
      {confirmRestore && (
        <div ref={attachDialog} aria-label="Confirm Restore" className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50 backdrop-blur-sm">
          <div className="card p-0 overflow-hidden w-full max-w-md animate-scale-in">
            <div className="flex items-center justify-between px-6 py-4 border-b border-slate-100 dark:border-slate-800">
              <h2 className="text-base font-semibold text-red-700 dark:text-red-400 flex items-center gap-2">
                <AlertTriangle size={16} /> Confirm Restore
              </h2>
              <button type="button" aria-label="Close" onClick={() => setConfirmRestore(null)} className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400"><X size={16} /></button>
            </div>
            <div className="p-6 space-y-4">
              <p className="text-sm text-slate-700 dark:text-slate-300">
                You are about to restore the database from:
              </p>
              <p className="font-mono text-sm bg-slate-100 dark:bg-slate-800 px-3 py-2 rounded-lg break-all">
                {confirmRestore === '__upload__' ? restoreFile?.name : confirmRestore}
              </p>
              {restorePreview?.kind === 'partial' ? (
                <div className="space-y-2 text-sm">
                  <p className="font-medium text-slate-800 dark:text-slate-100">
                    This is a partial backup. It contains:
                  </p>
                  <ul className="list-disc pl-5 text-slate-700 dark:text-slate-300">
                    {restorePreview.groups.map(g => <li key={g.key}>{g.label}</li>)}
                  </ul>
                  <p className="text-red-600 dark:text-red-400 font-medium">
                    ⚠ Only the records in these groups are replaced with the backup's version.
                    Everything else is left as it is. This cannot be undone.
                  </p>
                  {Object.keys(restorePreview.missing_links || {}).length > 0 && (
                    <p className="text-xs text-amber-700 dark:text-amber-300">
                      Some of these records also link to data that is not in the file
                      ({[...new Set(Object.values(restorePreview.missing_links).flat())].join(', ')}).
                      That is fine on this system as long as that data is still here.
                    </p>
                  )}
                </div>
              ) : (
                <p className="text-sm text-red-600 dark:text-red-400 font-medium">
                  ⚠ All current data will be overwritten. This cannot be undone.
                </p>
              )}
              <div className="flex justify-end gap-3 pt-2">
                <button
                  type="button"
                  onClick={() => setConfirmRestore(null)}
                  className="btn-outline py-2 px-4 text-sm"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={restoring}
                  onClick={() => {
                    if (confirmRestore === '__upload__') handleRestoreFromFile()
                    else handleRestoreFromStored(confirmRestore)
                  }}
                  className="py-2 px-4 rounded-lg text-sm font-medium bg-red-600 hover:bg-red-700 text-white disabled:opacity-60 inline-flex items-center gap-2"
                >
                  {restoring ? <RefreshCw size={14} className="animate-spin" /> : <Upload size={14} />}
                  {restoring ? 'Restoring…' : 'Yes, Restore Now'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

const VALID_TABS = new Set(['users', 'roles', 'permissions'])

function firstAllowedTab(user) {
  if (!user) return 'roles'
  if (userCanManageUsers(user)) return 'users'
  if (userCanManageRoles(user)) return 'roles'
  return 'roles'
}

function tabAllowedForUser(user, tabId) {
  if (tabId === 'users') return userCanManageUsers(user)
  return userCanManageRoles(user)
}

export default function AdminPanel() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const [tab, setTab] = useState('users')
  const [users, setUsers] = useState([])
  const [ministries, setMinistries] = useState([])
  const [departments, setDepartments] = useState([])
  const [units, setUnits] = useState([])
  const [roleDefs, setRoleDefs] = useState([])
  const [permissions, setPermissions] = useState([])
  const [loadingData, setLoadingData] = useState(true)

  useEffect(() => {
    if (user && !userCanAccessAdminPanel(user)) navigate('/', { replace: true })
  }, [user, navigate])

  useEffect(() => {
    if (!user) return
    const t = searchParams.get('tab')
    if (t === 'api-keys') {
      navigate('/admin/api-keys', { replace: true })
      return
    }
    if (t === 'settings') {
      navigate('/admin/system-config', { replace: true })
      return
    }
    if (t === 'backup') {
      navigate('/admin/backup-restore', { replace: true })
      return
    }
    if (t === 'security') {
      navigate('/admin/security', { replace: true })
      return
    }
    const ok = t && VALID_TABS.has(t) && tabAllowedForUser(user, t)
    if (ok) { setTab(t); return }
    const next = firstAllowedTab(user)
    setTab(next)
    setSearchParams(p => { p.set('tab', next); return p }, { replace: true })
  }, [searchParams, setSearchParams, user, navigate])

  const visibleTabs = useMemo(() => TABS.filter(({ needs }) => {
    if (needs === 'users') return userCanManageUsers(user)
    return userCanManageRoles(user)
  }), [user])

  const setTabParam = id => { setTab(id); setSearchParams({ tab: id }, { replace: true }) }

  const fetchAll = useCallback(async () => {
    setLoadingData(true)
    try {
      const settled = await Promise.allSettled([
        api.get('/users/'),
        fetchAllPaginated('/ministries/'),
        fetchAllPaginated('/departments/'),
        fetchAllPaginated('/units/'),
        api.get('/role-defs/'),
        api.get('/permissions/'),
      ])
      const pickList = i => {
        if (settled[i].status !== 'fulfilled') return []
        const v = settled[i].value
        if (Array.isArray(v)) return v
        const d = v?.data
        return d?.results ?? (Array.isArray(d) ? d : [])
      }
      setUsers(pickList(0))
      setMinistries(pickList(1))
      setDepartments(pickList(2))
      setUnits(pickList(3))
      setRoleDefs(pickList(4))
      setPermissions(pickList(5))
      try {
        await api.post('/departments/ensure-opsc/')
        const depts = await fetchAllPaginated('/departments/')
        setDepartments(depts)
        const unitsList = await fetchAllPaginated('/units/')
        setUnits(unitsList)
      } catch {
        /* ensure-opsc requires admin; departments/units already loaded above */
      }
    } finally { setLoadingData(false) }
    // BackupTab manages its own data fetch
  }, [])

  useEffect(() => { fetchAll() }, [fetchAll])

  if (!user || !userCanAccessAdminPanel(user)) return null

  return (
    <div className="p-6 space-y-6 max-w-7xl mx-auto">
      <div className="flex items-start justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 dark:text-slate-100">Administration</h1>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-0.5">Manage users, roles, and permission definitions. Use the sidebar for API keys, system configuration, security, and backups.</p>
        </div>
        <button type="button" onClick={fetchAll} disabled={loadingData} className="p-2 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-400 hover:text-slate-600 transition-colors disabled:opacity-50">
          <RefreshCw size={15} className={loadingData ? 'animate-spin' : ''} />
        </button>
      </div>

      <div className="flex gap-1 bg-slate-100 dark:bg-slate-800 p-1 rounded-xl w-fit flex-wrap">
        {visibleTabs.map(({ id, label, icon: Icon }) => (
          <button key={id} type="button" onClick={() => setTabParam(id)} className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-all ${tab === id ? 'bg-white dark:bg-slate-700 text-slate-900 dark:text-slate-100 shadow-sm' : 'text-slate-500 dark:text-slate-400 hover:text-slate-700'}`}>
            <Icon size={15} /> {label}
          </button>
        ))}
      </div>

      {loadingData ? (
        <div className="flex items-center justify-center h-48 text-slate-400 text-sm gap-2"><RefreshCw size={16} className="animate-spin" /> Loading…</div>
      ) : (
        <>
          {tab === 'users'       && <UsersTab users={users} ministries={ministries} departments={departments} units={units} onRefresh={fetchAll} />}
          {tab === 'roles'       && <RolesTab roleDefs={roleDefs} permissions={permissions} onRefresh={fetchAll} />}
          {tab === 'permissions' && <PermissionsTab permissions={permissions} onRefresh={fetchAll} />}
        </>
      )}
    </div>
  )
}
