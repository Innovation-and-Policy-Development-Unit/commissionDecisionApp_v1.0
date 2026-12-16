import {
  LayoutDashboard, FileText, BarChart3, Gavel, CalendarDays, Calendar, ScrollText, Bell, PenLine,
  Shield, ShieldAlert, Building2, Lock, Settings, HardDrive, MessageSquare, ClipboardList,
  Mail, BookOpen, Languages, Sparkles,
  TrendingUp, Users, History, CalendarCheck, AlertCircle, Tablet, Trash2,
  ListChecks, Flag, SlidersHorizontal, Zap, Compass, BellRing, NotebookPen, Eye,
} from 'lucide-react'
import {
  userCanAccessAdminPanel,
  userCanManageRoles,
  userCanManageTranslations,
  userCanViewAuditLog,
  userCanManageFeedback,
} from '../utils/adminAccess'
import { menuItemVisibleForUser } from '../utils/complianceAccess'

/**
 * Each group and item carries:
 *   - `label`     : English fallback (used when no translator is supplied)
 *   - `labelKey`  : i18next translation key (preferred when rendering with t())
 *   - `audience`  : all | compliance | secretariat | exclude_compliance
 *
 * Items may have a `children` array to create accordion sub-menus inside a group.
 */
const menuItems = [
  {
    group: 'Submissions',
    groupKey: 'nav.group_submissions',
    groupIcon: FileText,
    audience: 'all',
    items: [
      { label: 'Dashboard',   labelKey: 'nav.dashboard',   icon: LayoutDashboard, path: '/' },
      { label: 'Submissions', labelKey: 'nav.submissions', icon: FileText,        path: '/submissions' },
      { label: 'Lodge Signed Paper', labelKey: 'nav.lodge_signed_paper', icon: FileText, path: '/submissions/lodge-paper', userFlag: 'can_lodge_signed_paper' },
      { label: 'Lodge Papers (Batch)', labelKey: 'nav.lodge_signed_paper_batch', icon: FileText, path: '/submissions/lodge-paper/batch', userFlag: 'can_lodge_signed_paper' },
    ],
  },
  {
    group: 'Commission Decision',
    groupKey: 'nav.group_commission',
    groupIcon: Gavel,
    audience: 'opsc_internal',
    items: [
      {
        label: 'Meetings',
        labelKey: 'nav.sub_meetings',
        icon: CalendarDays,
        audience: 'secretariat',
        children: [
          { label: 'Meetings',      labelKey: 'nav.meetings',     icon: CalendarDays, path: '/secretariat/meetings',     audience: 'secretariat' },
          { label: 'Sitting Pack',  labelKey: 'sitting_pack.enter', icon: Tablet,     path: '/secretariat/agenda/sitting-pack', audience: 'secretariat' },
        ],
      },
      {
        label: 'Minutes & Agenda',
        labelKey: 'nav.sub_minutes_agenda',
        icon: FileText,
        children: [
          { label: 'Agenda',        labelKey: 'nav.agenda',        icon: ScrollText, path: '/secretariat/agenda',        audience: 'opsc_internal' },
          { label: 'Minutes',       labelKey: 'nav.minutes',       icon: FileText,   path: '/secretariat/minutes',       audience: 'opsc_internal' },
          { label: 'Minute intake', labelKey: 'nav.minute_intake', icon: PenLine,    path: '/secretariat/minute-intake', audience: 'secretariat_operator' },
          { label: 'My notes',      labelKey: 'nav.my_notes',      icon: NotebookPen, path: '/secretariat/agenda/my-notes', audience: 'opsc_internal' },
          { label: 'Deferred agenda', labelKey: 'nav.deferred_agenda', icon: History, path: '/secretariat/deferred-agenda', audience: 'opsc_internal' },
        ],
      },
      {
        label: 'Outcomes',
        labelKey: 'nav.sub_outcomes',
        icon: Gavel,
        children: [
          { label: 'Decisions',               labelKey: 'nav.decisions',     icon: Gavel,    path: '/secretariat/decisions',     audience: 'secretariat_operator' },
          // Tasks, the Secretary's report and the performance dashboard are one
          // job behind three routes; the page itself carries tabs between them.
          { label: 'Implementation',          labelKey: 'nav.implementation', icon: ListChecks, path: '/secretariat/tasks', audience: 'implementation',
            siblingPaths: ['/secretariat/implementation-report', '/implementation'] },
          { label: 'Notifications',           labelKey: 'nav.notifications', icon: Bell,     path: '/secretariat/notifications', audience: 'secretariat' },
        ],
      },
      {
        label: 'Management',
        labelKey: 'nav.sub_management',
        icon: Users,
        audience: 'secretariat',
        children: [
          { label: 'Workload', labelKey: 'nav.workload', icon: Users, path: '/workload', audience: 'secretariat' },
        ],
      },
    ],
  },
  {
    group: 'Operations',
    groupKey: 'nav.group_operations',
    groupIcon: TrendingUp,
    audience: 'secretariat',
    opsAccess: true,
    items: [
      { label: 'Commission Calendar',   labelKey: 'nav.calendar',              icon: CalendarCheck,   path: '/calendar',             visibility: 'ops' },
      { label: 'Awaiting decision',     labelKey: 'nav.awaiting_decision',     icon: AlertCircle,     path: '/pending-decisions',    visibility: 'ops' },
      { label: 'Ministry Performance',  labelKey: 'nav.ministry_performance',  icon: Building2,       path: '/ministry-performance', visibility: 'ops' },
      { label: 'Statistics reports',    labelKey: 'nav.statistics_reports',    icon: BookOpen,        path: '/annual-report',        roles: ['psc_secretary', 'deputy_secretary', 'psc_admin', 'senior_admin_officer'] },
    ],
  },
  {
    group: 'Intelligence',
    groupKey: 'nav.group_intelligence',
    groupIcon: Sparkles,
    audience: 'exclude_compliance',
    items: [
      { label: 'Flags',            labelKey: 'nav.flags',             icon: Flag,          path: '/intelligence/flags', siblingPaths: ['/integrity-flags'] },
      { label: 'Explorer',         labelKey: 'nav.explorer',          icon: Compass,       path: '/intelligence' },
      { label: 'Saved dashboards', labelKey: 'nav.saved_dashboards',  icon: LayoutDashboard, path: '/intelligence/dashboards' },
      { label: 'Reports & alerts', labelKey: 'nav.reports_alerts',    icon: BellRing,      path: '/intelligence/reports' },
      { label: 'Alert Rules',      labelKey: 'nav.alert_rules',       icon: SlidersHorizontal, path: '/intelligence/rules', roles: ['psc_manager'] },
      { label: 'Automations',      labelKey: 'nav.automations',       icon: Zap,           path: '/intelligence/automations', roles: ['psc_manager'] },
      { label: 'Report builder',   labelKey: 'nav.report_builder',    icon: FileText,      path: '/reports', roles: ['psc_officer', 'psc_admin', 'psc_secretary', 'deputy_secretary', 'senior_admin_officer', 'psc_commissioner', 'chairperson', 'psc_manager', 'hr_unit_manager', 'vipam_manager', 'odu_manager', 'csu_manager'] },
      { label: 'Knowledge Base',    labelKey: 'nav.wiki',          icon: BookOpen, path: '/wiki' },
    ],
  },
  {
    group: 'Administration',
    groupKey: 'nav.group_admin',
    groupIcon: Shield,
    adminAccess: true,
    audience: 'exclude_compliance',
    items: [
      {
        label: 'Access Control',
        labelKey: 'nav.sub_access_control',
        icon: Shield,
        children: [
          { label: 'Roles & Permissions',      labelKey: 'nav.roles_permissions',      icon: Shield,        path: '/admin/roles-permissions',      visibility: 'admin' },
          { label: 'Ministries, Departments & Units', labelKey: 'nav.ministries_departments', icon: Building2,     path: '/admin/ministries-departments', visibility: 'admin' },
          { label: 'PSC Form Types',           labelKey: 'nav.form_types',             icon: ClipboardList, path: '/admin/form-types',             visibility: 'admin' },
          { label: 'Agenda sections',          labelKey: 'nav.agenda_sections',        icon: ListChecks,    path: '/admin/agenda-sections',        visibility: 'admin' },
        ],
      },
      {
        label: 'Content',
        labelKey: 'nav.sub_content',
        icon: BookOpen,
        children: [
          { label: 'Email templates', labelKey: 'nav.email_templates', icon: Mail,      path: '/admin/email-templates', visibility: 'roles' },
          { label: 'Letter templates', labelKey: 'nav.letter_templates', icon: FileText, path: '/admin/letter-templates', visibility: 'roles' },
          { label: 'Daily Brief',     labelKey: 'nav.daily_brief',     icon: Calendar,  path: '/admin/daily-brief',     visibility: 'roles' },
          { label: 'UI translations', labelKey: 'nav.ui_translations', icon: Languages, path: '/admin/ui-translations', visibility: 'translations' },
        ],
      },
      {
        label: 'System',
        labelKey: 'nav.sub_system',
        icon: Settings,
        children: [
          { label: 'API Keys',        labelKey: 'nav.api_keys',      icon: Lock,      path: '/admin/api-keys',      visibility: 'roles' },
          { label: 'System Config',   labelKey: 'nav.system_config', icon: Settings,  path: '/admin/system-config', visibility: 'roles' },
          { label: 'Audit Trail',     labelKey: 'nav.audit_trail',   icon: History,   path: '/audit-trail',         visibility: 'audit' },
          { label: 'AI Reliability',  labelKey: 'nav.ai_reliability',icon: Zap,       path: '/ai-reliability',      visibility: 'roles' },
          { label: 'AI Outbound Log', labelKey: 'nav.ai_outbound',   icon: Eye,       path: '/admin/ai-outbound',   visibility: 'roles' },
          { label: 'Backup & Restore',labelKey: 'nav.backup_restore',icon: HardDrive, path: '/admin/backup-restore',visibility: 'roles' },
          { label: 'Trash Bin',       labelKey: 'nav.trash_bin',     icon: Trash2,    path: '/admin/trash',         visibility: 'roles' },
        ],
      },
      { label: 'Security',    labelKey: 'nav.security', icon: ShieldAlert,   path: '/admin/security', visibility: 'admin' },
      { label: 'User Feedback',labelKey: 'nav.feedback', icon: MessageSquare, path: '/admin/feedback', visibility: 'feedback' },
    ],
  },
]

// A menu item whose path is the parent of another item's path (e.g.
// /submissions and /submissions/lodge-paper) must only highlight on an exact
// match, otherwise NavLink's prefix matching lights up both entries at once.
// Detail pages under it (/submissions/123) still highlight the parent because
// no menu item claims those paths.
const allMenuPaths = []
const collectPaths = (items) => items.forEach((it) => {
  if (it.path) allMenuPaths.push(it.path)
  if (it.children) collectPaths(it.children)
})
menuItems.forEach((group) => collectPaths(group.items))
const markExactMatchItems = (items) => items.forEach((it) => {
  if (it.path && it.path !== '/' && allMenuPaths.some((p) => p.startsWith(`${it.path}/`))) {
    it.end = true
  }
  if (it.children) markExactMatchItems(it.children)
})
menuItems.forEach((group) => markExactMatchItems(group.items))

/**
 * A menu entry stays highlighted while the user is on one of its `siblingPaths`
 * — sibling routes that belong to the same area and are reached by tabs on the
 * page rather than by their own menu entry.
 */
export function entryIsActive(entry, pathname, isActive) {
  if (isActive) return true
  if (!entry?.siblingPaths) return false
  return entry.siblingPaths.some((p) => pathname === p || pathname.startsWith(`${p}/`))
}

export function translateLabel(entry, t) {
  if (!entry) return ''
  const key = entry.labelKey || entry.groupKey
  const fallback = entry.label ?? entry.group ?? ''
  if (!t || !key) return fallback
  const translated = t(key)
  return translated === key ? fallback : translated
}

export function getAllPaths(items) {
  const paths = []
  items.forEach(item => {
    if (item.path) paths.push(item.path)
    if (item.children) item.children.forEach(c => { if (c.path) paths.push(c.path) })
  })
  return paths
}

export function flattenItems(items) {
  const flat = []
  items.forEach(item => {
    if (item.children) {
      flat.push({ type: 'header', label: item.label, labelKey: item.labelKey })
      item.children.forEach(c => flat.push({ type: 'link', ...c }))
    } else {
      flat.push({ type: 'link', ...item })
    }
  })
  return flat
}

/** Check whether a single item passes its visibility rule for adminAccess groups */
function passesAdminVisibility(vis, user, feedbackEnabled) {
  if (vis === 'admin') return userCanAccessAdminPanel(user)
  if (vis === 'roles') return userCanManageRoles(user)
  if (vis === 'audit') return userCanViewAuditLog(user)
  if (vis === 'feedback') return feedbackEnabled && userCanManageFeedback(user)
  if (vis === 'translations') return userCanManageTranslations(user)
  return true
}

/** Filter a single admin item (may have children) */
function filterAdminItem(item, user, feedbackEnabled) {
  if (!menuItemVisibleForUser(item, user)) return null

  if (item.children) {
    // Parent sub-menu: keep it if at least one child is visible
    const visibleChildren = item.children.filter(child => {
      if (!menuItemVisibleForUser(child, user)) return false
      return passesAdminVisibility(child.visibility ?? 'admin', user, feedbackEnabled)
    })
    if (visibleChildren.length === 0) return null
    return { ...item, children: visibleChildren }
  }

  // Leaf item
  return passesAdminVisibility(item.visibility ?? 'admin', user, feedbackEnabled) ? item : null
}

export function getVisibleMenuForUser(user, feedbackEnabled = true) {
  return menuItems
    .map((group) => {
      if (!menuItemVisibleForUser({ audience: group.audience ?? 'all' }, user)) {
        return null
      }

      if (group.opsAccess) {
        if (!user) return null
        const items = group.items.filter((item) => {
          if (!menuItemVisibleForUser(item, user)) return false
          const vis = item.visibility ?? 'ops'
          if (vis === 'ops') return true  // visible to all secretariat users
          if (vis === 'audit') return userCanViewAuditLog(user)
          return true
        })
        if (items.length === 0) return null
        return { ...group, items }
      }

      if (group.adminAccess) {
        if (!user) return null
        const showGroup =
          userCanAccessAdminPanel(user) || userCanViewAuditLog(user) || userCanManageFeedback(user)
        if (!showGroup) return null
        const items = group.items
          .map(item => filterAdminItem(item, user, feedbackEnabled))
          .filter(Boolean)
        if (items.length === 0) return null
        return { ...group, items }
      }

      const items = group.items
        .map((item) => {
          if (!menuItemVisibleForUser(item, user)) return null
          if (item.children) {
            const children = item.children.filter((c) => menuItemVisibleForUser(c, user))
            if (children.length === 0) return null
            return { ...item, children }
          }
          return item
        })
        .filter(Boolean)
      if (items.length === 0) return null
      return { ...group, items }
    })
    .filter(Boolean)
}

export default menuItems
