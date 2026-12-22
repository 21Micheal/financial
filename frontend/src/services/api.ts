/**
 * api.ts — Axios client for the Financial System backend.
 *
 * fix #7A: 401 response interceptor attempts one token refresh before logging out.
 */
import axios from 'axios'
import { useAuthStore } from '../store/authStore'

const API_BASE_URL = import.meta.env.VITE_API_URL || '/api/v1'

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  headers: { 'Content-Type': 'application/json' },
})

// ── Request interceptor: attach Bearer token ───────────────────────────────
apiClient.interceptors.request.use((config) => {
  const { accessToken } = useAuthStore.getState()
  if (accessToken) {
    config.headers.Authorization = `Bearer ${accessToken}`
  }
  return config
})

// ── Response interceptor: silent token refresh on 401 (fix #7A) ───────────
let isRefreshing = false
let refreshQueue: Array<(token: string) => void> = []

function processQueue(newToken: string) {
  refreshQueue.forEach((resolve) => resolve(newToken))
  refreshQueue = []
}

apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    const original = error.config
    if (
      error.response?.status !== 401 ||
      original._retry ||
      original.url?.includes('/auth/token/refresh/') ||
      original.url?.includes('/auth/login/') ||
      original.url?.includes('/auth/oidc/exchange/')
    ) {
      return Promise.reject(error)
    }

    const { refreshToken, setTokens, logout } = useAuthStore.getState()
    if (!refreshToken) {
      logout()
      return Promise.reject(error)
    }

    if (isRefreshing) {
      return new Promise((resolve) => {
        refreshQueue.push((token) => {
          original.headers.Authorization = `Bearer ${token}`
          resolve(apiClient(original))
        })
      })
    }

    original._retry = true
    isRefreshing = true

    try {
      const { data } = await axios.post(`${API_BASE_URL}/auth/token/refresh/`, {
        refresh: refreshToken,
      })
      setTokens(data.access, data.refresh)
      processQueue(data.access)
      original.headers.Authorization = `Bearer ${data.access}`
      return apiClient(original)
    } catch {
      // Refresh failed — clear local state and let RequireAuth redirect to /login.
      // Do NOT call oidcLogout() here: signoutRedirect() would navigate the
      // browser mid-request, breaking the current page and causing loops.
      logout()
      return Promise.reject(error)
    } finally {
      isRefreshing = false
    }
  }
)

// ── API surface ────────────────────────────────────────────────────────────
export const authAPI = {
  login:        (email: string, password: string) =>
    apiClient.post('/auth/login/', { email, password }),
  verifyOTP:    (userId: string, otp: string) =>
    apiClient.post('/auth/verify-otp/', { user_id: userId, otp }),
  me:           (token: string) =>
    axios.get(`${API_BASE_URL}/auth/me/`, {
      headers: { Authorization: `Bearer ${token}` },
    }),
  refreshToken: (refresh: string) =>
    apiClient.post('/auth/token/refresh/', { refresh }),
  exchangeOidc: (idToken: string) =>
    apiClient.post('/auth/oidc/exchange/', { id_token: idToken }),
  logout:       (refresh: string) =>
    apiClient.post('/auth/logout/', { refresh }),
  changePassword: (currentPassword: string, newPassword: string) =>
    apiClient.post('/auth/change-password/', {
      current_password: currentPassword,
      new_password: newPassword,
    }),
  redeemBreakGlass: (token: string) =>
    apiClient.get(`/auth/break-glass-redeem/?token=${encodeURIComponent(token)}`),
}

export const configAPI = {
  getConfig: () => apiClient.get('/config/'),
}

export const launcherAPI = {
  getLicensedSystems: () => apiClient.get('/launcher/systems/'),
  initiateSSO:        (system: string) => apiClient.post(`/launcher/sso/${system}/`),
}

export type ManagedUserRole = 'platform_admin' | 'admin' | 'financial_user' | 'auditor'

export interface ManagedUser {
  id: string
  email: string
  first_name: string
  last_name: string
  role: ManagedUserRole | string
  organization_id: string | null
  organization_name: string | null
  is_active: boolean
  keycloak_id: string | null
  is_staff: boolean
  is_superuser: boolean
  warning?: string
  detail?: string
  invitation_sent?: boolean
  /** Shown once when Keycloak email invite is unavailable. */
  temporary_password?: string
}

export interface ManagedOrganization {
  id: string
  name: string
  code: string
}

export const usersAPI = {
  list: (q?: string) =>
    apiClient.get<{ count: number; results: ManagedUser[] }>(
      '/auth/users/',
      { params: q ? { q } : undefined },
    ),
  create: (payload: {
    email: string
    first_name: string
    last_name: string
    role: ManagedUserRole
    organization_id?: string | null
    is_active?: boolean
  }) => apiClient.post<ManagedUser>('/auth/users/', payload),
  update: (id: string, payload: Partial<{
    first_name: string
    last_name: string
    role: ManagedUserRole
    organization_id: string | null
    is_active: boolean
  }>) => apiClient.patch<ManagedUser>(`/auth/users/${id}/`, payload),
  organizations: () =>
    apiClient.get<ManagedOrganization[]>('/auth/organizations/'),
}

// ── Business Unit Administration (BUA) ───────────────────────────────────────
export type BUAGroupType = 'LIVE' | 'STORE' | 'PACKED_STORE'
export type BUAConnectionStatus = 'ONLINE' | 'GOING_OFFLINE' | 'OFFLINE'
export type BUASetupStatus = 'DRAFT' | 'INCOMPLETE' | 'READY'
export type BUAConnectivityStatus =
  | 'NOT_CONFIGURED'
  | 'CONFIGURED_DISCONNECTED'
  | 'CONNECTED'
  | 'ERROR'

export interface BUABusinessUnitNode {
  id: string
  entity_type: 'BUSINESS_UNIT'
  domain_id: string
  group_id: string
  business_unit_group: string
  business_unit_code: string
  code: string
  name: string
  description: string
  lookup_code?: string
  short_heading?: string
  group_type: BUAGroupType
  group_type_display: string
  is_live_environment: boolean
  archive_designation?: 'LIVE' | 'ARCHIVE'
  archive_designation_display?: string
  status: BUAConnectionStatus
  status_display: string
  setup_status: BUASetupStatus
  setup_status_display: string
  synchronisation_required: boolean
  sync_reason: string
  active_operators: number
  ssc_active: boolean
  ssc_connectivity_status: BUAConnectivityStatus
  ssc_connectivity_display: string
  action_code: string
  action_date: string | null
  action_time: string | null
  comment: string
  language_code: string
  language_description: string
  has_posted_transactions: boolean
  allowed_actions: string[]
}

export interface BUAGroupNode {
  id: string
  entity_type: 'GROUP'
  domain_id: string
  code: string
  name: string
  business_unit_group: string
  business_unit_code: string
  group_type: BUAGroupType
  group_type_display: string
  status: BUAConnectionStatus
  status_display: string
  synchronisation_required: boolean
  sync_reason: string
  active_operators: number
  ssc_active: boolean
  ssc_connectivity_status: BUAConnectivityStatus
  ssc_connectivity_display: string
  action_code: string
  action_date: string | null
  action_time: string | null
  comment: string
  language_code: string
  language_description: string
  business_unit_count: number
  max_business_units: number
  allowed_actions: string[]
  business_units: BUABusinessUnitNode[]
}

export interface BUADomainNode {
  id: string
  entity_type: 'DOMAIN'
  organization_id: string
  organization_name: string
  organization_code: string
  code: string
  name: string
  business_unit_group: string
  business_unit_code: string
  group_type: 'DOMAIN'
  group_type_display: string
  status: BUAConnectionStatus
  status_display: string
  synchronisation_required: boolean
  sync_reason: string
  active_operators: number
  ssc_active: boolean
  ssc_connectivity_status: BUAConnectivityStatus
  ssc_connectivity_display: string
  action_code: string
  action_date: string | null
  action_time: string | null
  comment: string
  language_code: string
  language_description: string
  allowed_actions: string[]
  group_count?: number
  business_unit_count?: number
}

export interface BUAPermissions {
  can_view_dashboard: boolean
  can_switch_organization: boolean
  can_create_group: boolean
  can_amend_group: boolean
  can_rename_group: boolean
  can_create_bu: boolean
  can_amend_bu: boolean
  can_manage_bun: boolean
  can_manage_addresses: boolean
  can_copy_bu: boolean
  can_move_bu: boolean
  can_change_status: boolean
  can_take_offline: boolean
  can_put_online: boolean
  can_force_disconnect: boolean
  can_synchronize_bu: boolean
  can_resolve_sync?: boolean
  can_archive_bu?: boolean
  can_delete_archive?: boolean
  can_switch_off_archive_auditing?: boolean
  can_view_archive_history?: boolean
  can_view_archive_failures?: boolean
  can_pack_bu?: boolean
  can_convert_store_group?: boolean
  can_delete_bu?: boolean
  can_access_advanced_admin?: boolean
  can_check_referential_integrity?: boolean
  can_enable_trusted_constraints?: boolean
  can_clear_work_tables?: boolean
  can_perform_housekeeping?: boolean
  can_update_base_language?: boolean
  can_amend_base_language?: boolean
  can_recreate_foreign_keys?: boolean
  can_view_ledger_books?: boolean
  can_create_budget_ledger?: boolean
  can_amend_ledger?: boolean
  can_deactivate_ledger?: boolean
  can_manage_budget_labels?: boolean
  can_configure_ledger_setup?: boolean
  can_assign_budget_ledgers?: boolean
  can_manage_report_models?: boolean
  can_regenerate_filter_dictionary?: boolean
  can_view_ledger_audit?: boolean
  can_view_setup_readiness?: boolean
  can_configure_ssc: boolean
  can_view_jobs: boolean
  can_view_audit: boolean
  can_view_bua_history?: boolean
  can_generate_report: boolean
  is_read_only: boolean
}

export interface BUADashboardResponse {
  organizations: ManagedOrganization[]
  selected_organization_id: string
  max_business_units_per_group: number
  permissions: BUAPermissions
  domains?: BUADomainNode[]
  domain: BUADomainNode
  groups: BUAGroupNode[]
  pagination: {
    page: number
    page_size: number
    total_groups: number
    total_pages: number
  }
  summary: {
    total_groups: number
    total_business_units: number
    live_units: number
    store_units: number
    packed_store_units: number
    online_units: number
    going_offline_units: number
    offline_units: number
    sync_required_count: number
    domain_active_operators: number
  }
}

export interface BUAAuditLogEntry {
  id: string
  organization_id: string | null
  domain_id: string | null
  entity_type: string
  entity_id: string
  entity_code: string
  action_code: string
  action_description: string
  operator_email: string
  occurred_at: string
  action_date: string | null
  action_time: string | null
  previous_values: Record<string, unknown>
  new_values: Record<string, unknown>
  comment: string
  result: string
  is_cross_organization: boolean
  group_code_snapshot?: string
  target_group_code?: string
  target_bu_code?: string
  source_environment?: string
  target_environment?: string
  post_action_status?: string
  operation_job_id?: string | null
}

export interface BUABusinessUnitDetail extends BUABusinessUnitNode {
  organization_id: string
  organization_name: string
  domain_name: string
  copied_from_id: string | null
  copied_from_code: string | null
  copy_metadata: {
    source_bu_id?: string
    source_code?: string
    source_group_id?: string
    source_group_type?: BUAGroupType
    copy_configuration?: boolean
    copy_transaction_data?: boolean
    transaction_data_copied?: boolean
    copied_by?: string
    copied_at?: string
  }
  is_operationally_ready: boolean
  created_at: string
  updated_at: string
}

export interface BUAFinancialCalendar {
  id: string
  domain_id: string
  code: string
  name: string
  fiscal_year: number
  period_count: number
  is_active: boolean
}

export interface BUAGeneralEntries {
  pivot_currency: 1 | 2 | 3
  v2_post_rule: string
  v3_value_type: string
  data_access_group_id: string | null
  data_access_group_code: string | null
  primary_budget_ledger: string
  purchase_commitment_ledger: string
  expected_revenue_ledger: string
  financial_calendar_id: string | null
  financial_calendar_name: string | null
  max_periods: number
  effective_max_periods: number
  calendar_override_active: boolean
  form_background_color: string
  allow_duplicate_coa_names: boolean
  allow_duplicate_customer_names: boolean
  allow_duplicate_supplier_names: boolean
  decimal_separator: string
  thousand_separator: string
  order_fulfilment_decimal_places: number
  date_format: 'EUROPEAN' | 'AMERICAN' | 'ORIENTAL'
  month_format: 'NUMERICAL' | 'ALPHABETICAL'
  date_separator: string
  archive_to_bu_id: string | null
  archive_to_bu_code: string | null
  archive_from_bu_id: string | null
  archive_from_bu_code: string | null
  archive_designation?: 'LIVE' | 'ARCHIVE'
  data_archived: boolean
  payment_drive_path: string | null
  payment_drive_restricted: boolean
  payment_drive_warnings: string[]
  config_version: number
  previews: {
    sample_number: string
    sample_date: string
  }
}

export interface BUACurrencyCode {
  id: string
  domain_id: string
  code: string
  name: string
  decimal_places: number
  is_active: boolean
}

export interface BUAExchangeRate {
  id: string
  domain_id: string
  from_currency: string
  to_currency: string
  rate: string
  is_active: boolean
  fiscal_year?: number
  period_number?: number
  effective_date?: string
}

export interface BUAAccountReference {
  id: string
  domain_id: string
  business_unit_id: string | null
  account_code: string
  name: string
  account_type: 'ASSET' | 'LIABILITY' | 'EQUITY' | 'REVENUE' | 'EXPENSE' | 'MEMO'
  is_memo: boolean
  is_active: boolean
}

export interface BUAValue1Config {
  v1_name: string
  v1_currency_code: string
  v1_post_rule: 'MUST_ENTER' | 'CALCULATED_IF_NOT_ENTERED'
  v1_decimal_places: number
  v1_balancing_mode: 'MANUAL' | 'AUTOMATIC'
  v1_rounding_threshold: string
  v1_credit_account_code: string
  v1_debit_account_code: string
}

export interface BUAValue2Config {
  v2_name: string
  v2_post_rule: 'UNDEFINED' | 'ONLY_IF_ENTERED' | 'CALCULATED_IF_NOT_ENTERED'
  v2_balancing_mode: 'NONE' | 'MANUAL'
  v2_credit_account_code: string
  v2_debit_account_code: string
}

export interface BUAValue3Config {
  v3_value_type: 'NOT_DEFINED' | 'SECOND_BASE' | 'REPORTING'
  v3_name: string
  v3_currency_code: string
  v3_post_rule: 'UNDEFINED' | 'ALWAYS_CALCULATED'
  v3_decimal_places: number
  v3_balancing_mode: 'NONE' | 'AUTOMATIC'
  v3_rounding_threshold: string
  v3_credit_account_code: string
  v3_debit_account_code: string
}

export interface BUAValue4Config {
  v4_enabled: boolean
  v4_name: string
  v4_currency_mode: 'NOT_DEFINED' | 'FIXED' | 'VARIABLE'
  v4_currency_code: string
  v4_post_rule: 'UNDEFINED' | 'ONLY_IF_ENTERED' | 'CALCULATED_IF_NOT_ENTERED' | 'ALWAYS_CALCULATED'
  v4_decimal_places: number
  v4_balancing_mode: 'NONE' | 'MANUAL' | 'AUTOMATIC'
  v4_rounding_threshold: string
  v4_credit_account_code: string
  v4_debit_account_code: string
}

export interface BUAValue5Config {
  v5_enabled: boolean
  v5_name: string
  v5_currency_code: string
  v5_rate_source_value: 1 | 2 | 3
  v5_post_rule: 'UNDEFINED' | 'RATE_ONLY'
}

export interface BUAMemoConfig {
  memo_enabled: boolean
  memo_name: string
  memo_unit_label: string
  memo_post_rule: 'UNDEFINED' | 'OPTIONAL' | 'REQUIRED_FOR_MEMO_ACCOUNTS'
  memo_decimal_places: number
}

export interface BUADataAccessMember {
  id: string
  user_id: string
  email: string
  full_name: string
  role: string
}

export interface BUADataAccessGroup {
  id: string
  domain_id: string
  code: string
  name: string
  description: string
  is_active: boolean
  business_unit_codes: string[]
  members: BUADataAccessMember[]
}

export interface BUADirectUserGrant {
  id: string
  user_id: string
  email: string
  full_name: string
  role: string
  read_only: boolean
  granted_by_email: string | null
  created_at: string
}

export interface BUAOrganizationUserSummary {
  id: string
  email: string
  full_name: string
  role: string
}

export interface BUAOperationLock {
  id: string
  domain_id: string
  business_unit_id: string | null
  business_unit_code: string | null
  operation_type: string
  operation_type_display: string
  locked_by_email: string
  acquired_at: string
  expires_at: string
  released_at: string | null
  is_active: boolean
  notes: string
}

export interface BUADataAccessContext {
  assigned_data_access_group_id: string | null
  assigned_data_access_group_code: string | null
  data_access_groups: BUADataAccessGroup[]
  direct_user_grants: BUADirectUserGrant[]
  organization_users: BUAOrganizationUserSummary[]
  active_locks: BUAOperationLock[]
}

export interface BUAPaymentTermsGroup {
  id: string
  domain_id: string
  code: string
  name: string
  net_days: number
  description: string
  is_active: boolean
}

export interface BUAPaymentMethod {
  id: string
  domain_id: string
  code: string
  name: string
  direction: 'PAYMENT' | 'RECEIPT' | 'BOTH'
  direction_display: string
  description: string
  is_active: boolean
}

export interface BUAAddressRecord {
  id: string
  domain_id: string
  address_code: string
  description: string
  contact_name: string
  line_1: string
  line_2: string
  line_3: string
  city: string
  state_county: string
  postal_code: string
  country: string
  telephone: string
  alt_telephone: string
  email: string
  notes: string
  is_active: boolean
  created_at: string
  updated_at: string
}

export type BUAAddressDesignation =
  | 'PRIMARY'
  | 'REGISTERED'
  | 'PHYSICAL'
  | 'POSTAL'
  | 'DEFAULT_INVOICE'

export interface BUAAddressLink {
  id: string
  designation: BUAAddressDesignation
  designation_display: string
  address_id: string
  address_code: string
  address: BUAAddressRecord
  notes: string
}

export interface BUANameAndAddresses {
  business_unit_id: string
  business_unit_code: string
  name: string
  description: string
  lookup_code: string
  short_heading: string
  payment_terms_group_id: string | null
  payment_terms_group_code: string | null
  payment_terms_group_name: string | null
  payment_terms_informational_note: string
  email: string
  invoice_address_id: string | null
  invoice_address_code: string | null
  invoice_address: BUAAddressRecord | null
  web_url: string
  preferred_payment_method_id: string | null
  preferred_payment_method_code: string | null
  payment_receipt_method_id: string | null
  payment_receipt_method_code: string | null
  address_links: BUAAddressLink[]
}

export interface BUANameAndAddressesResponse extends BUANameAndAddresses {
  reference_options: {
    addresses: BUAAddressRecord[]
    payment_terms_groups: BUAPaymentTermsGroup[]
    payment_methods: BUAPaymentMethod[]
    address_designations: Array<{ value: BUAAddressDesignation; label: string }>
  }
}

export interface BUASetupResponse {
  header: BUABusinessUnitDetail
  name_and_addresses?: BUANameAndAddresses
  general_entries: BUAGeneralEntries
  value1: BUAValue1Config
  value2: BUAValue2Config
  value3: BUAValue3Config
  value4: BUAValue4Config
  value5: BUAValue5Config
  memo: BUAMemoConfig
  data_access: BUADataAccessContext
  currency_readiness_issues: string[]
  ledger_assignments?: LedgerAssignmentsResponse
  readiness?: SetupReadinessResponse
  warnings?: string[]
  reference_options: {
    financial_calendars: BUAFinancialCalendar[]
    currency_codes: BUACurrencyCode[]
    accounts: BUAAccountReference[]
    data_access_groups: Array<{ id: string; code: string; name: string }>
    addresses?: BUAAddressRecord[]
    payment_terms_groups?: BUAPaymentTermsGroup[]
    payment_methods?: BUAPaymentMethod[]
    address_designations?: Array<{ value: BUAAddressDesignation; label: string }>
    archive_candidates: Array<{
      id: string
      code: string
      name: string
      group_name: string
      group_type: BUAGroupType
    }>
  }
}

export interface BUAMoveGroupSummary {
  id: string
  code: string
  name: string
  group_type: BUAGroupType
  group_type_display: string
  current_unit_count?: number
  max_business_units?: number
}

export interface BUAMoveValidationResult {
  eligible: boolean
  blocking_reasons: string[]
  warnings: string[]
  source_group: BUAMoveGroupSummary
  destination_group: BUAMoveGroupSummary | null
}

export interface BUADisconnectPreflight {
  entity_type: 'GROUP' | 'BUSINESS_UNIT'
  entity_id: string
  entity_code: string
  entity_name: string
  current_status: BUAConnectionStatus
  can_take_offline: boolean
  blocking_reasons?: string[]
  active_operators_count: number
  active_sessions: Array<{
    id: string
    user_id: string
    user_email: string
    session_scope: string
    business_unit_code: string | null
    last_heartbeat_at: string
    idle_seconds: number
  }>
  active_locks: Array<{
    id: string
    operation_type: string
    business_unit_code?: string | null
    notes: string
  }>
  integrations: Array<{
    integration: string
    label: string
    configured: boolean
    connectivity_status: BUAConnectivityStatus
    will_suspend: boolean
  }>
  group_units_breakdown?: Array<{
    id: string
    code: string
    name: string
    status: BUAConnectionStatus
    status_display: string
    active_operators: number
    active_locks: string[]
    ssc_status: BUAConnectivityStatus
    eligibility: string
  }>
}

export interface BUAPutOnlineCheck {
  entity_type: 'GROUP' | 'BUSINESS_UNIT'
  entity_id: string
  code: string
  name: string
  group_type?: BUAGroupType
  eligible?: boolean
  reasons?: string[]
  units?: Array<{
    id: string
    code: string
    name: string
    status: BUAConnectionStatus
    eligible: boolean
    reasons: string[]
  }>
}

export interface BUAOperationJob {
  id: string
  operation_type: string
  operation_type_display: string
  organization_id: string
  domain_id: string | null
  group_id: string | null
  business_unit_id: string | null
  entity_type_snapshot: string
  entity_code_snapshot: string
  entity_name_snapshot: string
  status: string
  status_display: string
  stage: string
  progress_percent: number
  records_total: number
  records_processed: number
  records_succeeded: number
  records_excluded: number
  records_failed: number
  warnings_json: string[]
  result_summary_json: Record<string, unknown>
  error_details: string
  comment: string
  requested_by_email: string
  started_at: string | null
  completed_at: string | null
  created_at: string
}

export interface BUASessionContext {
  domain_id: string
  domain_name: string
  default_business_unit: {
    id: string
    code: string
    name: string
    status: BUAConnectionStatus
    group_name: string
    usable: boolean
  } | null
  default_usable: boolean
  fallback_required: boolean
  fallback_reason: string
  available_online_units: Array<{
    id: string
    code: string
    name: string
    group_name: string
    read_only: boolean
  }>
  all_units_offline: boolean
  all_online_unready?: boolean
  can_enter_operations: boolean
  can_continue_in_bua: boolean
  banner_message: string
}

export const buaAPI = {
  getDashboard: (params?: {
    organization_id?: string
    search?: string
    group_type?: string
    status?: string
    sync_required?: string
    ordering?: string
    page?: number
    page_size?: number
  }) => apiClient.get<BUADashboardResponse>('/bua/dashboard/', { params }),

  listGroups: (organizationId?: string) =>
    apiClient.get<{ results: BUAGroupNode[] }>('/bua/groups/', {
      params: organizationId ? { organization_id: organizationId } : undefined,
    }),

  createGroup: (payload: {
    organization_id?: string
    code: string
    name: string
    group_type: BUAGroupType
    connection_status?: BUAConnectionStatus
    language_code?: string
    language_description?: string
    ssc_active?: boolean
    comment?: string
  }) => apiClient.post<BUAGroupNode>('/bua/groups/', payload),

  amendGroup: (
    groupId: string,
    payload: Partial<{
      name: string
      group_type: BUAGroupType
      language_code: string
      language_description: string
      ssc_active: boolean
      comment: string
    }>,
  ) => apiClient.patch<BUAGroupNode>(`/bua/groups/${groupId}/`, payload),

  listBusinessUnits: (organizationId?: string) =>
    apiClient.get<{ results: BUABusinessUnitNode[] }>('/bua/business-units/', {
      params: organizationId ? { organization_id: organizationId } : undefined,
    }),

  getBusinessUnit: (buId: string) =>
    apiClient.get<BUABusinessUnitDetail>(`/bua/business-units/${buId}/`),

  createBusinessUnit: (payload: {
    group_id: string
    code: string
    name: string
    description?: string
    language_code?: string
    language_description?: string
    ssc_active?: boolean
    comment?: string
  }) => apiClient.post<BUABusinessUnitDetail>('/bua/business-units/', payload),

  amendBusinessUnit: (
    buId: string,
    payload: Partial<{
      group_id: string
      name: string
      description: string
      language_code: string
      language_description: string
      ssc_active: boolean
      setup_status: BUASetupStatus
      comment: string
    }>,
  ) => apiClient.patch<BUABusinessUnitDetail>(`/bua/business-units/${buId}/`, payload),

  copyBusinessUnit: (payload: {
    source_business_unit_id: string
    destination_group_id: string
    new_code: string
    new_name: string
    new_description?: string
    copy_configuration: boolean
    copy_transaction_data: boolean
    comment?: string
  }) => apiClient.post<BUABusinessUnitDetail>('/bua/business-units/copy/', payload),

  getSetup: (buId: string) =>
    apiClient.get<BUASetupResponse>(`/bua/business-units/${buId}/setup/`),

  saveSetup: (
    buId: string,
    payload: {
      header?: Partial<{
        group_id: string
        name: string
        description: string
        language_description: string
        ssc_active: boolean
        setup_status: BUASetupStatus
      }>
      general_entries?: Partial<{
        pivot_currency: number
        data_access_group_id: string | null
        primary_budget_ledger: string
        purchase_commitment_ledger: string
        expected_revenue_ledger: string
        financial_calendar_id: string | null
        max_periods: number
        form_background_color: string
        allow_duplicate_coa_names: boolean
        allow_duplicate_customer_names: boolean
        allow_duplicate_supplier_names: boolean
        decimal_separator: string
        thousand_separator: string
        order_fulfilment_decimal_places: number
        date_format: 'EUROPEAN' | 'AMERICAN' | 'ORIENTAL'
        month_format: 'NUMERICAL' | 'ALPHABETICAL'
        date_separator: string
        archive_to_bu_id: string | null
        payment_drive_path: string
      }>
      value1?: Partial<BUAValue1Config>
      value2?: Partial<BUAValue2Config>
      value3?: Partial<BUAValue3Config>
      value4?: Partial<BUAValue4Config>
      value5?: Partial<BUAValue5Config>
      memo?: Partial<BUAMemoConfig>
      comment?: string
    },
  ) => apiClient.patch<BUASetupResponse>(`/bua/business-units/${buId}/setup/`, payload),

  validateSetup: (buId: string, payload: Record<string, unknown>) =>
    apiClient.post<{
      valid: boolean
      warnings?: string[]
      effective_max_periods?: number
      currency_readiness_issues?: string[]
    }>(`/bua/business-units/${buId}/setup/validate/`, payload),

  createCurrencyCode: (payload: {
    organization_id?: string
    code: string
    name: string
    decimal_places: number
    is_active?: boolean
  }) => apiClient.post<BUACurrencyCode>('/bua/reference/currencies/', payload),

  createPeriodRate: (payload: {
    organization_id?: string
    from_currency: string
    to_currency: string
    fiscal_year: number
    period_number: number
    rate: string
  }) => apiClient.post<BUAExchangeRate>('/bua/reference/rates/period/', payload),

  createDailyRate: (payload: {
    organization_id?: string
    from_currency: string
    to_currency: string
    effective_date: string
    rate: string
  }) => apiClient.post<BUAExchangeRate>('/bua/reference/rates/daily/', payload),

  createAccountReference: (payload: {
    organization_id?: string
    business_unit_id?: string
    account_code: string
    name: string
    account_type: BUAAccountReference['account_type']
    is_memo?: boolean
  }) => apiClient.post<BUAAccountReference>('/bua/reference/accounts/', payload),

  listCalendars: (organizationId?: string) =>
    apiClient.get<{ results: BUAFinancialCalendar[] }>('/bua/calendars/', {
      params: organizationId ? { organization_id: organizationId } : undefined,
    }),

  createCalendar: (payload: {
    organization_id?: string
    code: string
    name: string
    fiscal_year: number
    period_count: number
    is_active?: boolean
  }) => apiClient.post<BUAFinancialCalendar>('/bua/calendars/', payload),

  heartbeat: (payload: {
    session_key: string
    organization_id?: string
    business_unit_id?: string
  }) => apiClient.post('/bua/sessions/heartbeat/', payload),

  disconnect: (payload: {
    session_key: string
    organization_id?: string
    business_unit_id?: string
  }) => apiClient.post('/bua/sessions/disconnect/', payload),

  transitionStatus: (
    entityType: 'DOMAIN' | 'GROUP' | 'BUSINESS_UNIT',
    entityId: string,
    payload: {
      status: BUAConnectionStatus
      comment?: string
      force_disconnect?: boolean
    },
  ) => apiClient.post(`/bua/entities/${entityType}/${entityId}/status/`, payload),

  getAuditLogs: (params?: {
    organization_id?: string
    entity_type?: string
    entity_id?: string
    entity_code?: string
    bu_code?: string
    group_code?: string
    target_bu_code?: string
    target_environment?: string
    action_code?: string
    result?: string
    date_from?: string
    date_to?: string
    search?: string
    page?: number
    page_size?: number
  }) =>
    apiClient.get<{
      count: number
      page?: number
      page_size?: number
      total_pages?: number
      results: BUAAuditLogEntry[]
    }>('/bua/audit-logs/', { params }),

  createDataAccessGroup: (payload: {
    organization_id?: string
    code: string
    name: string
    description?: string
    is_active?: boolean
    comment?: string
  }) => apiClient.post<BUADataAccessGroup>('/bua/data-access-groups/', payload),

  updateDataAccessGroup: (
    dagId: string,
    payload: {
      name?: string
      description?: string
      is_active?: boolean
      comment?: string
    },
  ) => apiClient.patch<BUADataAccessGroup>(`/bua/data-access-groups/${dagId}/`, payload),

  addDagMember: (dagId: string, payload: { user_id?: string; email?: string; comment?: string }) =>
    apiClient.post<BUADataAccessGroup>(`/bua/data-access-groups/${dagId}/members/`, payload),

  removeDagMember: (dagId: string, userId: string) =>
    apiClient.delete<BUADataAccessGroup>(`/bua/data-access-groups/${dagId}/members/${userId}/`),

  updateBuAccess: (
    buId: string,
    payload: {
      data_access_group_id?: string | null
      user_id?: string
      email?: string
      read_only?: boolean
      comment?: string
    },
  ) => apiClient.post<BUADataAccessContext>(`/bua/business-units/${buId}/access/`, payload),

  revokeBuUserAccess: (buId: string, userId: string) =>
    apiClient.delete<BUADataAccessContext>(`/bua/business-units/${buId}/access/users/${userId}/`),

  checkModuleAccess: (
    buId: string,
    payload: { user_id?: string; write?: boolean; enforce?: boolean; module_name?: string },
  ) =>
    apiClient.post<{
      allowed: boolean
      read_only?: boolean
      reasons?: string[]
      via?: string[]
      detail?: string
    }>(`/bua/business-units/${buId}/access/check/`, payload),

  acquireLock: (
    buId: string,
    payload: { operation_type: string; ttl_seconds?: number; notes?: string },
  ) => apiClient.post<BUAOperationLock>(`/bua/business-units/${buId}/locks/`, payload),

  releaseLock: (lockId: string, comment?: string) =>
    apiClient.post<BUAOperationLock>(`/bua/locks/${lockId}/release/`, { comment }),

  controlSSC: (
    buId: string,
    payload: { action: 'configure' | 'check'; ssc_active?: boolean; simulate_reachable?: boolean; comment?: string },
  ) => apiClient.post<BUABusinessUnitDetail>(`/bua/business-units/${buId}/ssc/`, payload),

  renameGroup: (groupId: string, payload: { new_name: string; comment?: string }) =>
    apiClient.post<BUAGroupNode>(`/bua/groups/${groupId}/rename/`, payload),

  getBuNameAndAddresses: (buId: string) =>
    apiClient.get<BUANameAndAddressesResponse>(`/bua/business-units/${buId}/name-and-addresses/`),

  updateBuNameAndAddresses: (
    buId: string,
    payload: {
      bun?: {
        name?: string
        description?: string
        lookup_code?: string
        short_heading?: string
        payment_terms_group_id?: string | null
        email?: string
        invoice_address_id?: string | null
        invoice_address_code?: string | null
        web_url?: string
        preferred_payment_method_id?: string | null
        payment_receipt_method_id?: string | null
      }
      address_links?: Array<{
        designation: BUAAddressDesignation
        address_id?: string | null
        address_code?: string | null
        notes?: string
      }>
      comment?: string
    },
  ) => apiClient.patch<BUANameAndAddressesResponse>(`/bua/business-units/${buId}/name-and-addresses/`, payload),

  listAddresses: (params?: { organization_id?: string; search?: string; include_inactive?: boolean }) =>
    apiClient.get<{ results: BUAAddressRecord[] }>('/bua/addresses/', { params }),

  createAddress: (payload: Partial<BUAAddressRecord> & { organization_id?: string; address_code: string; description: string; comment?: string }) =>
    apiClient.post<BUAAddressRecord>('/bua/addresses/', payload),

  updateAddress: (addrId: string, payload: Partial<BUAAddressRecord> & { comment?: string }) =>
    apiClient.patch<BUAAddressRecord>(`/bua/addresses/${addrId}/`, payload),

  listPaymentTermsGroups: (organizationId?: string) =>
    apiClient.get<{ results: BUAPaymentTermsGroup[] }>('/bua/payment-terms-groups/', {
      params: organizationId ? { organization_id: organizationId } : undefined,
    }),

  createPaymentTermsGroup: (payload: {
    organization_id?: string
    code: string
    name: string
    net_days?: number
    description?: string
    comment?: string
  }) => apiClient.post<BUAPaymentTermsGroup>('/bua/payment-terms-groups/', payload),

  listPaymentMethods: (organizationId?: string) =>
    apiClient.get<{ results: BUAPaymentMethod[] }>('/bua/payment-methods/', {
      params: organizationId ? { organization_id: organizationId } : undefined,
    }),

  createPaymentMethod: (payload: {
    organization_id?: string
    code: string
    name: string
    direction: 'PAYMENT' | 'RECEIPT' | 'BOTH'
    description?: string
    comment?: string
  }) => apiClient.post<BUAPaymentMethod>('/bua/payment-methods/', payload),

  validateMoveBu: (buId: string, destinationGroupId?: string) =>
    apiClient.post<BUAMoveValidationResult>(`/bua/business-units/${buId}/move/validate/`, {
      destination_group_id: destinationGroupId || null,
    }),

  moveBu: (buId: string, payload: { destination_group_id: string; comment?: string }) =>
    apiClient.post<{ business_unit: BUABusinessUnitDetail; job: BUAOperationJob }>(
      `/bua/business-units/${buId}/move/`,
      payload,
    ),

  getDisconnectPreflight: (entityType: 'GROUP' | 'BUSINESS_UNIT', entityId: string) =>
    apiClient.get<BUADisconnectPreflight>(
      `/bua/entities/${entityType}/${entityId}/disconnect-preflight/`,
    ),

  takeOffline: (
    entityType: 'GROUP' | 'BUSINESS_UNIT',
    entityId: string,
    payload: {
      mode?: 'auto' | 'drain'
      force_disconnect?: boolean
      suspend_integrations?: boolean
      comment?: string
    },
  ) =>
    apiClient.post<{
      entity_status: BUAConnectionStatus
      job_id: string
      succeeded_count?: number
      failed_count?: number
      unit_results: Array<{
        id: string
        code: string
        name: string
        outcome: string
        status: BUAConnectionStatus
        reason: string
      }>
    }>(`/bua/entities/${entityType}/${entityId}/take-offline/`, payload),

  checkPutOnline: (entityType: 'GROUP' | 'BUSINESS_UNIT', entityId: string) =>
    apiClient.get<BUAPutOnlineCheck>(`/bua/entities/${entityType}/${entityId}/put-online/`),

  putOnline: (
    entityType: 'GROUP' | 'BUSINESS_UNIT',
    entityId: string,
    payload: { business_unit_ids?: string[]; comment?: string },
  ) =>
    apiClient.post<{
      entity_status: BUAConnectionStatus
      job_id: string
      succeeded_count?: number
      blocked_count?: number
      unit_results: Array<{
        id: string
        code: string
        name: string
        outcome: string
        status: BUAConnectionStatus
        reasons: string[]
      }>
    }>(`/bua/entities/${entityType}/${entityId}/put-online/`, payload),

  getSessionContext: (organizationId?: string) =>
    apiClient.get<BUASessionContext>('/bua/sessions/context/', {
      params: organizationId ? { organization_id: organizationId } : undefined,
    }),

  setDefaultBusinessUnit: (payload: {
    organization_id?: string
    default_business_unit_id: string | null
  }) => apiClient.patch<BUASessionContext>('/bua/sessions/context/', payload),

  listJobs: (
    organizationId?: string,
    operationType?: string,
    extraParams?: { status?: string; search?: string; page?: number; page_size?: number },
  ) =>
    apiClient.get<{
      count?: number
      page?: number
      page_size?: number
      total_pages?: number
      results: BUAOperationJob[]
    }>('/bua/jobs/', {
      params: {
        ...(organizationId ? { organization_id: organizationId } : {}),
        ...(operationType ? { operation_type: operationType } : {}),
        ...(extraParams || {}),
      },
    }),

  getJob: (jobId: string) => apiClient.get<BUAOperationJob>(`/bua/jobs/${jobId}/`),

  retryJob: (jobId: string) =>
    apiClient.post<{ retried_from: string; result: Record<string, unknown> }>(`/bua/jobs/${jobId}/retry/`, {}),

  listSyncJobs: (params?: { organization_id?: string; entity_type?: string; entity_id?: string }) =>
    apiClient.get<{ jobs: BUASyncJob[] }>('/bua/sync/jobs/', { params }),

  analyzeSync: (payload: {
    entity_type: 'BUSINESS_UNIT' | 'GROUP'
    entity_id: string
    target_mode?: 'DOMAIN' | 'PACKED_SNAPSHOT'
    comment?: string
  }) => apiClient.post<BUASyncJob>('/bua/sync/analyze/', payload),

  getSyncJob: (jobId: string) => apiClient.get<BUASyncJob>(`/bua/sync/jobs/${jobId}/`),

  validateSyncJob: (jobId: string, comment = '') =>
    apiClient.post<BUASyncJob>(`/bua/sync/jobs/${jobId}/validate/`, { comment }),

  listSyncConflicts: (
    jobId: string,
    params?: {
      object_type?: string
      is_mandatory?: string
      resolution?: string
      validation_result?: string
      search?: string
    },
  ) =>
    apiClient.get<{ sync_job_id: string; count: number; items: BUASyncConflictItem[] }>(
      `/bua/sync/jobs/${jobId}/conflicts/`,
      { params },
    ),

  resolveSyncConflict: (
    jobId: string,
    itemId: string,
    payload: {
      resolution: BUASyncResolution
      mapped_target_code?: string
      new_target_code?: string
      comment?: string
    },
  ) =>
    apiClient.post<{ item: BUASyncConflictItem; job: BUASyncJob }>(
      `/bua/sync/jobs/${jobId}/conflicts/${itemId}/resolve/`,
      payload,
    ),

  bulkResolveSyncConflicts: (
    jobId: string,
    payload: {
      item_ids?: string[]
      filters?: {
        object_type?: string
        is_mandatory?: string
        resolution?: string
        validation_result?: string
      }
      resolution: BUASyncResolution
      mapped_target_code?: string
      dry_run?: boolean
      comment?: string
    },
  ) =>
    apiClient.post<{
      dry_run: boolean
      total_matched: number
      eligible_count: number
      rejected_count: number
      items: Array<{
        id: string
        object_type: string
        business_unit_code: string
        record_code: string
        eligible: boolean
        validation_result: BUASyncObjectResult
        validation_message: string
      }>
      job: BUASyncJob
    }>(`/bua/sync/jobs/${jobId}/conflicts/bulk-resolve/`, payload),

  executeSyncJob: (jobId: string, payload?: { preview_only?: boolean; comment?: string }) =>
    apiClient.post<{
      preview_only?: boolean
      idempotent_replay?: boolean
      sync_status: BUASyncStatus
      can_execute?: boolean
      unresolved_count?: number
      failed_count?: number
      planned_actions?: Array<{
        id: string
        object_type: string
        business_unit_code: string
        record_code: string
        resolution: BUASyncResolution
        mapped_target_code: string
        new_target_code: string
      }>
      completion_report?: Record<string, unknown>
      job: BUASyncJob
    }>(`/bua/sync/jobs/${jobId}/execute/`, payload || {}),

  getArchiveContext: (buId: string) =>
    apiClient.get<BUAArchiveContext>(`/bua/business-units/${buId}/archive/context/`),

  executeArchiveJob: (
    buId: string,
    payload: {
      is_delete_only?: boolean
      confirm_delete_only?: boolean
      confirm_bu_code?: string
      ledger_archive?: boolean
      archive_period?: number | null
      order_fulfilment_archive?: boolean
      archive_cutoff_date?: string | null
      switch_off_detail_auditing?: boolean
      generate_failure_reasons?: boolean
      comment?: string
    },
  ) => apiClient.post<BUAArchiveJob>(`/bua/business-units/${buId}/archive/execute/`, payload),

  cancelArchiveJob: (jobId: string) =>
    apiClient.post<BUAArchiveJob>(`/bua/archive/jobs/${jobId}/cancel/`),

  listArchiveHistory: (params?: {
    organization_id?: string
    bu_code?: string
    archive_code?: string
    date_from?: string
    date_to?: string
  }) => apiClient.get<{ results: BUAArchiveJob[] }>('/bua/archive/history/', { params }),

  listArchiveFailureReasons: (params?: {
    organization_id?: string
    transaction_type?: string
    bu_code?: string
    archive_code?: string
    active_only?: string
  }) =>
    apiClient.get<{ transaction_types: string[]; results: BUAArchiveFailureReason[] }>(
      '/bua/archive/failure-reasons/',
      { params },
    ),

  listPackManifests: (params?: { organization_id?: string; target_group_id?: string }) =>
    apiClient.get<{ results: BUAPackManifest[] }>('/bua/pack/manifests/', { params }),

  validatePack: (payload: {
    source_group_id?: string | null
    source_bu_ids?: string[]
    target_group_id: string
    suppress_transactions?: boolean
    reporting_backup_set?: boolean
  }) => apiClient.post<BUAPackValidationResponse>('/bua/pack/validate/', payload),

  executePack: (payload: {
    source_group_id?: string | null
    source_bu_ids?: string[]
    target_group_id: string
    suppress_transactions?: boolean
    reporting_backup_set?: boolean
    comment?: string
  }) => apiClient.post<BUAPackManifest>('/bua/pack/execute/', payload),

  validateConvertToLive: (groupId: string) =>
    apiClient.get<BUAConvertToLiveValidation>(`/bua/groups/${groupId}/convert-to-live/validate/`),

  convertStoreToLive: (
    groupId: string,
    payload: { confirm_convert: boolean; comment?: string },
  ) => apiClient.post<BUAConvertToLiveResult>(`/bua/groups/${groupId}/convert-to-live/`, payload),

  assessBusinessUnitDelete: (buId: string) =>
    apiClient.get<BUADeleteAssessment>(`/bua/business-units/${buId}/delete/assess/`),

  confirmBusinessUnitDelete: (
    buId: string,
    payload: {
      confirm_code: string
      confirm_acknowledge: boolean
      backup_confirmed: boolean
      backup_reference: string
      comment?: string
    },
  ) => apiClient.post<BUADeleteResult>(`/bua/business-units/${buId}/delete/confirm/`, payload),

  // Stage 7 — Advanced Business Unit Administration
  runReferentialIntegrityCheck: (payload: {
    organization_id?: string
    scope_type: 'DOMAIN' | 'GROUP' | 'BUSINESS_UNIT'
    group_id?: string | null
    business_unit_id?: string | null
    auto_flag_sync?: boolean
    comment?: string
  }) => apiClient.post<BUAIntegrityCheckResult>('/bua/advanced/referential-integrity/', payload),

  getIntegrityIssues: (jobId: string, params?: { organization_id?: string; severity?: string }) =>
    apiClient.get<BUAIntegrityIssuesResponse>(`/bua/jobs/${jobId}/integrity-issues/`, { params }),

  inspectTrustedConstraints: (params?: { organization_id?: string }) =>
    apiClient.get<BUAConstraintsInspection>('/bua/advanced/trusted-constraints/', { params }),

  enableTrustedConstraints: (payload: { organization_id?: string; comment?: string }) =>
    apiClient.post<BUAConstraintsValidationResult>('/bua/advanced/trusted-constraints/', payload),

  previewClearWorkTables: (params?: { organization_id?: string; business_unit_id?: string }) =>
    apiClient.get<BUAWorkTablesPreview>('/bua/advanced/work-tables/clear/', { params }),

  executeClearWorkTables: (payload: {
    organization_id?: string
    business_unit_id?: string | null
    dry_run?: boolean
    confirm_execute?: boolean
    selected_keys?: string[]
    comment?: string
    transfer_desk_days?: number
    reconciliation_mgr_days?: number
    control_desk_days?: number
    control_desk_interface_days?: number
    stale_session_days?: number
    expired_lock_days?: number
    draft_sync_days?: number
    is_scheduled?: boolean
  }) => apiClient.post<BUAWorkTablesExecutionResult>('/bua/advanced/work-tables/clear/', payload),

  previewHousekeeping: (params?: { organization_id?: string }) =>
    apiClient.get<BUAHousekeepingPreview>('/bua/advanced/housekeeping/', { params }),

  executeHousekeeping: (payload: {
    organization_id?: string
    selected_keys?: string[]
    comment?: string
  }) => apiClient.post<BUAHousekeepingResult>('/bua/advanced/housekeeping/', payload),

  previewAmendBaseLanguage: (params?: { organization_id?: string; target_language_code?: string }) =>
    apiClient.get<BUABaseLanguagePreview>('/bua/advanced/language/amend-base/', { params }),

  amendBaseLanguage: (payload: {
    organization_id?: string
    language_code: string
    language_description?: string
    propagate_to_units?: boolean
    confirm_change: boolean
    comment?: string
  }) => apiClient.post<BUABaseLanguageResult>('/bua/advanced/language/amend-base/', payload),

  listLocalizationTexts: (params?: { organization_id?: string; language_code?: string }) =>
    apiClient.get<{
      domain_language_code: string
      domain_language_description: string
      results: BUALocalizationText[]
    }>('/bua/advanced/language/descriptions/', { params }),

  saveLocalizationText: (payload: {
    organization_id?: string
    language_code?: string
    object_type: 'FILTER' | 'DOCUMENT_FORMAT' | 'ROLE' | 'SYSTEM_DESCRIPTION'
    object_key: string
    description: string
    is_user_custom: boolean
  }) => apiClient.post<BUALocalizationText>('/bua/advanced/language/descriptions/', payload),

  updateBaseLanguageDescriptions: (payload: {
    organization_id?: string
    target_language_code?: string
    overwrite_custom?: boolean
    confirm_overwrite?: boolean
    preview?: boolean
    comment?: string
  }) => apiClient.post<BUAUpdateDescriptionsResponse>('/bua/advanced/language/update-descriptions/', payload),

  inspectForeignKeys: (params?: {
    organization_id?: string
    scope_type?: 'DOMAIN' | 'BUSINESS_UNIT'
    business_unit_id?: string
  }) => apiClient.get<BUAForeignKeysResult>('/bua/advanced/foreign-keys/recreate/', { params }),

  recreateForeignKeys: (payload: {
    organization_id?: string
    scope_type: 'DOMAIN' | 'BUSINESS_UNIT'
    business_unit_id?: string | null
    comment?: string
  }) => apiClient.post<BUAForeignKeysResult>('/bua/advanced/foreign-keys/recreate/', payload),

  getSetupReadiness: (buId: string) =>
    apiClient.get<SetupReadinessResponse>(`/bua/business-units/${buId}/readiness/`),

  getReport: (params: {
    organization_id?: string
    scope_type?: 'DOMAIN' | 'GROUP' | 'BUSINESS_UNIT'
    group_id?: string
    business_unit_id?: string
    group_type?: string
    status?: string
  }) => apiClient.get<BUAReportPayload>('/bua/report/', { params }),

  downloadReport: (
    exportFmt: 'pdf' | 'xlsx',
    params: {
      organization_id?: string
      scope_type?: 'DOMAIN' | 'GROUP' | 'BUSINESS_UNIT'
      group_id?: string
      business_unit_id?: string
      group_type?: string
      status?: string
    },
  ) =>
    apiClient.get<Blob>('/bua/report/', {
      params: { ...params, export: exportFmt },
      responseType: 'blob',
    }),
}

export const erpRegistryAPI = {
  listFunctions: (params?: { q?: string; module?: string }) =>
    apiClient.get<{ results: ERPFunctionEntry[] }>('/erp/functions/', { params }),

  lookupFunction: (lookup: string) =>
    apiClient.get<ERPFunctionEntry>('/erp/functions/', { params: { lookup } }),
}

export const ledgerAPI = {
  listBooks: (params?: {
    business_unit_id?: string
    search?: string
    ledger_type?: 'ACTUAL' | 'BUDGET' | ''
    status?: 'ACTIVE' | 'INACTIVE' | ''
  }) => apiClient.get<LedgerBooksListResponse>('/ledger/books/', { params }),

  getBookDetail: (bookId: string) =>
    apiClient.get<LedgerBookDetail>(`/ledger/books/${bookId}/`),

  createBudgetLedger: (payload: {
    business_unit_id: string
    ledger_code: string
    ledger_name: string
    description?: string
    label_code?: string
    label_name?: string
    label_description?: string
    setup_overrides?: Partial<LedgerSetupFields> | null
    comment?: string
  }) => apiClient.post<LedgerBookDetail>('/ledger/books/create-budget/', payload),

  amendBook: (
    bookId: string,
    payload: Partial<{
      ledger_name: string
      description: string
      status: 'ACTIVE' | 'INACTIVE'
      comment: string
    }>,
  ) => apiClient.patch<LedgerBookDetail>(`/ledger/books/${bookId}/`, payload),

  listBudgetLabels: (businessUnitId: string) =>
    apiClient.get<BudgetLabelsResponse>('/ledger/budget-labels/', {
      params: { business_unit_id: businessUnitId },
    }),

  createBudgetLabel: (payload: {
    business_unit_id: string
    ledger_book_id: string
    label_code: string
    label_name: string
    description?: string
  }) => apiClient.post('/ledger/budget-labels/', payload),

  amendBudgetLabel: (
    labelId: string,
    payload: Partial<{
      ledger_book_id: string
      label_code: string
      label_name: string
      description: string
    }>,
  ) => apiClient.patch(`/ledger/budget-labels/${labelId}/`, payload),

  getLedgerSetup: (businessUnitId: string, ledgerBookId?: string) =>
    apiClient.get<LedgerSetupBundle>('/ledger/setup/', {
      params: {
        business_unit_id: businessUnitId,
        ...(ledgerBookId ? { ledger_book_id: ledgerBookId } : {}),
      },
    }),

  saveLedgerSetup: (
    payload: Partial<LedgerSetupFields> & {
      business_unit_id: string
      ledger_book_id?: string | null
      clear_override?: boolean
      comment?: string
    },
  ) => apiClient.put<LedgerSetupBundle>('/ledger/setup/', payload),

  getAssignments: (buId: string) =>
    apiClient.get<LedgerAssignmentsResponse>(`/ledger/assignments/${buId}/`),

  saveAssignments: (
    buId: string,
    payload: {
      primary_budget_ledger: string
      purchase_commitment_ledger: string
      expected_revenue_ledger: string
      comment?: string
    },
  ) => apiClient.put<LedgerAssignmentsResponse>(`/ledger/assignments/${buId}/`, payload),

  listReportModels: (params?: { organization_id?: string; business_unit_id?: string }) =>
    apiClient.get<ReportModelsContextResponse>('/ledger/report-models/', { params }),

  createReportModel: (payload: {
    organization_id?: string
    code: string
    name: string
    description?: string
    report_category: ReportModelCategory
    is_active?: boolean
  }) => apiClient.post('/ledger/report-models/', payload),

  amendReportModel: (
    modelId: string,
    payload: Partial<{
      code: string
      name: string
      description: string
      report_category: ReportModelCategory
      is_active: boolean
    }>,
  ) => apiClient.patch(`/ledger/report-models/${modelId}/`, payload),

  attachReportModelToBU: (
    buId: string,
    payload: { report_model_id: string; attach?: boolean; is_enabled?: boolean; is_default?: boolean },
  ) => apiClient.post<ReportModelsContextResponse>(`/ledger/business-units/${buId}/report-models/`, payload),

  getFilterDictionaryState: (buId: string) =>
    apiClient.get<FilterDictionaryState>(`/ledger/filter-dictionary/${buId}/regenerate/`),

  regenerateFilterDictionary: (buId: string, simulateFailure = false) =>
    apiClient.post<FilterDictionaryState>(`/ledger/filter-dictionary/${buId}/regenerate/`, {
      simulate_failure: simulateFailure,
    }),

  listAuditLogs: (params?: { organization_id?: string; bu_code?: string }) =>
    apiClient.get<{ count: number; results: BUAAuditLogEntry[] }>('/ledger/audit-logs/', { params }),
}

export type BUASyncStatus =
  | 'NOT_REQUIRED'
  | 'SYNCHRONIZATION_REQUIRED'
  | 'READY_FOR_VALIDATION'
  | 'VALIDATION_IN_PROGRESS'
  | 'READY_FOR_SYNCHRONIZATION'
  | 'FAILED_VALIDATION'
  | 'SYNCHRONIZING'
  | 'COMPLETED'
  | 'FAILED_SYNCHRONIZATION'

export type BUASyncObjectResult = 'PASSED' | 'RESOLVED' | 'FAILED' | 'VERIFICATION_REQUIRED'

export type BUASyncResolution =
  | 'UNRESOLVED'
  | 'USE_TARGET'
  | 'USE_SOURCE'
  | 'CREATE_NEW'
  | 'CREATE_IN_TARGET'
  | 'MAP_TO_EXISTING'
  | 'IGNORE'

export interface BUASyncObjectSummary {
  id: string
  object_type: string
  object_label: string
  total: number
  reserved: number
  ignored: number
  created_using_source: number
  map_to_existing: number
  mapped_to_new_name: number
  target_used: number
  target_overwritten: number
  target_refreshed: number
  unresolved: number
  validation_result: BUASyncObjectResult
  validation_result_display: string
  validation_notes: string
}

export interface BUASyncConflictItem {
  id: string
  sync_job_id: string
  business_unit_id: string | null
  business_unit_code: string
  object_type: string
  object_label: string
  record_code: string
  parent_record_code: string
  is_mandatory: boolean
  is_reserved: boolean
  referenced_by_mandatory: boolean
  exists_in_target: boolean
  source_payload: Record<string, unknown>
  target_payload: Record<string, unknown>
  diff_fields: Array<{ field: string; source: unknown; target: unknown }>
  children_preview: Array<Record<string, unknown>>
  available_target_codes: string[]
  proposed_resolution: BUASyncResolution
  resolution: BUASyncResolution
  resolution_display: string
  mapped_target_code: string
  new_target_code: string
  validation_result: BUASyncObjectResult
  validation_result_display: string
  validation_message: string
  resolved_by_email: string | null
  resolved_at: string | null
  applied_at: string | null
}

export interface BUASyncJob {
  id: string
  operation_job: BUAOperationJob
  domain_id: string
  domain_name: string
  entity_type: 'BUSINESS_UNIT' | 'GROUP'
  entity_code: string
  entity_name: string
  source_group_id: string | null
  source_bu_id: string | null
  target_mode: 'DOMAIN' | 'PACKED_SNAPSHOT'
  target_mode_display: string
  sync_status: BUASyncStatus
  sync_status_display: string
  is_group_batch: boolean
  unit_results: Array<{
    id: string
    code: string
    name: string
    sync_required: boolean
    conflict_count?: number
    unresolved_count?: number
    failed_count?: number
    ready?: boolean
    synchronized?: boolean
  }>
  object_summaries: BUASyncObjectSummary[]
  total_conflicts: number
  unresolved_count: number
  any_failed: boolean
  can_execute: boolean
  validation_summary: Record<string, unknown>
  completion_report: {
    sync_job_id?: string
    completed_at?: string
    target_mode?: string
    actions_applied_count?: number
    units_synchronized?: Array<{ code: string; name: string; synchronized: boolean }>
    applied_actions?: Array<{
      object_type: string
      record_code: string
      business_unit_code: string
      resolution: string
      action: string
      code: string
    }>
  }
  created_by_email: string | null
  created_at: string
  updated_at: string
  completed_at: string | null
}

export interface BUAArchiveContext {
  business_unit: {
    id: string
    code: string
    name: string
    archive_designation: 'LIVE' | 'ARCHIVE'
    data_archived: boolean
    active_archived_traces: number
  }
  prerequisites: {
    is_archive_bu: boolean
    live_bu: { id: string; code: string; name: string } | null
    archive_bu: { id: string; code: string; name: string } | null
    checks: Array<{ key: string; label: string; passed: boolean; detail: string }>
    can_archive: boolean
    can_delete_only: boolean
  }
  calendar: {
    id: string
    code: string
    name: string
    fiscal_year: number
    fiscal_year_start_date: string | null
    period_count: number
    current_open_period: number
  } | null
  login_date: string
  modules: {
    ledger_archive: { implemented: boolean; label: string; reason: string }
    order_fulfilment_archive: { implemented: boolean; label: string; reason: string }
  }
  permissions: {
    can_switch_off_auditing: boolean
  }
}

export interface BUAArchiveJob {
  id: string
  operation_job: BUAOperationJob
  domain_id: string
  live_bu_id: string | null
  archive_bu_id: string | null
  live_bu_code: string
  archive_bu_code: string
  archive_code: string
  is_delete_only: boolean
  ledger_archive_requested: boolean
  archive_period: number | null
  order_fulfilment_archive_requested: boolean
  archive_cutoff_date: string | null
  switch_off_detail_auditing: boolean
  audit_restored_verified: boolean
  generate_failure_reasons: boolean
  totals_by_category: Record<string, number | null>
  ledger_total: number | null
  sales_order_total: number | null
  purchase_order_total: number | null
  movement_order_total: number | null
  business_line_import_total: number | null
  picking_list_total: number | null
  purchase_invoice_total: number | null
  purchase_requisition_total: number | null
  receipt_total: number | null
  receipt_note_total: number | null
  sales_invoice_total: number | null
  failure_count: number
  comment: string
  requested_by_email: string
  started_at: string | null
  completed_at: string | null
  created_at: string
}

export interface BUAArchiveFailureReason {
  id: string
  archive_job_id: string
  archive_code: string
  business_unit_code: string
  transaction_type: string
  transaction_id: string
  transaction_reference: string
  failure_reason: string
  is_active_latest: boolean
  created_at: string
}

export interface BUAPackValidationResponse {
  valid: boolean
  issues: string[]
  warnings: string[]
  source_group: { id: string; code: string; name: string }
  target_group: {
    id: string
    code: string
    name: string
    group_type: BUAGroupType
    group_type_display: string
  }
  source_units: Array<{ id: string; code: string; name: string; has_posted_transactions: boolean }>
  storage_architecture_note: string
}

export interface BUAPackManifest {
  id: string
  operation_job: BUAOperationJob
  domain_id: string
  source_group_id: string | null
  source_bu_id: string | null
  target_group_id: string | null
  target_group_type: BUAGroupType
  target_group_type_display: string
  pack_code: string
  source_group_code: string
  source_bu_codes: string[]
  target_group_code: string
  packed_bu_ids: string[]
  suppress_transactions: boolean
  reporting_backup_set: boolean
  reporting_backup_snapshot: Record<string, unknown>
  domain_snapshot: Record<string, unknown>
  included_categories: string[]
  excluded_categories: string[]
  objects_copied: number
  objects_skipped: number
  unit_results: Array<{
    source_bu_id: string
    source_code: string
    packed_bu_id: string
    packed_code: string
    status: BUAConnectionStatus
    objects_copied: number
    objects_skipped: number
  }>
  schema_version: string
  erp_version: string
  comment: string
  requested_by_email: string
  created_at: string
  completed_at: string | null
}

export interface BUAConvertToLiveValidation {
  group: {
    id: string
    code: string
    name: string
    group_type: BUAGroupType
    group_type_display: string
    unit_count: number
  }
  checks: Array<{ key: string; label: string; passed: boolean; detail: string }>
  can_convert: boolean
  post_conversion_note: string
}

export interface BUAConvertToLiveResult {
  group_id: string
  group_code: string
  group_type: BUAGroupType
  connection_status: BUAConnectionStatus
  converted_unit_count: number
  converted_unit_codes: string[]
  job_id: string
}

export interface BUADeleteAssessment {
  business_unit: {
    id: string
    code: string
    name: string
    group_code: string
    group_name: string
    group_type: BUAGroupType
    group_type_display: string
    connection_status: BUAConnectionStatus
    setup_status: BUASetupStatus
    archive_designation: 'LIVE' | 'ARCHIVE'
    has_posted_transactions: boolean
    sync_required: boolean
  }
  can_delete: boolean
  blockers: Array<{ key: string; label: string; detail: string }>
  warnings: Array<{ key: string; label: string; detail: string }>
  module_dependencies: Array<{
    module_key: string
    module_label: string
    implemented: boolean
    blocking: boolean
    count: number | null
    detail: string
  }>
  internal_dependencies: {
    user_access_grants: number
    user_defaults: number
    bu_account_references: number
    address_links: number
    child_copies: number
    has_bun_config: boolean
  }
  preserved_history: {
    archive_jobs: number
    sync_jobs: number
    pack_manifests: number
    bua_audit_logs: number
  }
}

export interface BUADeleteResult {
  deleted: boolean
  deleted_bu_id: string
  deleted_bu_code: string
  deleted_bu_name: string
  group_code: string
  backup_reference: string
  job_id: string
}

export interface BUAIntegrityIssue {
  id: string
  entity_type: string
  entity_code: string
  table_or_object: string
  record_identifier: string
  expected_relationship: string
  actual_relationship: string
  description: string
  severity: 'ERROR' | 'WARNING'
  recommended_correction: string
  is_resolved: boolean
  created_at: string
}

export interface BUAIntegrityCheckResult {
  job_id: string
  status: string
  scope_type: string
  entity_code: string
  checks_executed: number
  error_count: number
  warning_count: number
  total_issues: number
  flagged_sync_units: string[]
  adapters: Array<{ module_key: string; module_label: string; implemented: boolean; issues: number }>
}

export interface BUAIntegrityIssuesResponse {
  job_id: string
  operation_type: string
  status: string
  summary: Record<string, unknown>
  issues: BUAIntegrityIssue[]
}

export interface BUAConstraintsInspection {
  database_vendor: string
  total_constraints: number
  trusted_count: number
  untrusted_count: number
  constraints: Array<{
    table_name: string
    constraint_name: string
    constraint_type: string
    is_trusted: boolean
    definition: string
  }>
  untrusted: Array<{
    table_name: string
    constraint_name: string
    constraint_type: string
    is_trusted: boolean
    definition: string
  }>
}

export interface BUAConstraintsValidationResult extends BUAConstraintsInspection {
  job_id: string
  status: string
  newly_validated: string[]
  failed_validations: Array<Record<string, unknown>>
}

export interface BUAWorkTablePolicy {
  id: string
  domain_id: string
  business_unit_id: string | null
  transfer_desk_days: number
  reconciliation_mgr_days: number
  control_desk_days: number
  control_desk_interface_days: number
  stale_session_days: number
  expired_lock_days: number
  draft_sync_days: number
  is_scheduled: boolean
  last_run_at: string | null
}

export interface BUAWorkTableCategory {
  key: string
  label: string
  policy_field: string
  retention_days: number
  implemented: boolean
  eligible_count: number | null
  note: string
}

export interface BUAWorkTablesPreview {
  scope_type: string
  business_unit_code: string
  policy: BUAWorkTablePolicy
  total_eligible: number
  categories: BUAWorkTableCategory[]
}

export interface BUAWorkTablesExecutionResult {
  dry_run: boolean
  executed: boolean
  job_id?: string
  status?: string
  total_deleted?: number
  total_eligible?: number
  policy: BUAWorkTablePolicy
  categories?: BUAWorkTableCategory[]
  results?: Array<{ key: string; label: string; implemented: boolean; deleted: number | null }>
}

export interface BUAHousekeepingPreview {
  domain_code: string
  tasks: Array<{
    key: string
    label: string
    description: string
    implemented: boolean
    pending_count: number | null
  }>
}

export interface BUAHousekeepingResult {
  job_id: string
  status: string
  total_processed: number
  tasks: Array<{
    key: string
    label: string
    implemented: boolean
    processed: number | null
    detail: string
  }>
}

export interface BUABaseLanguagePreview {
  current_language_code: string
  current_language_description: string
  target_language_code: string
  supported_languages: Array<{ code: string; description: string }>
  impact: {
    groups_count: number
    business_units_count: number
    existing_custom_descriptions: number
    target_language_existing_rows: number
  }
}

export interface BUABaseLanguageResult {
  job_id: string
  language_code: string
  language_description: string
  propagated_groups: number
  propagated_units: number
}

export interface BUALocalizationText {
  id: string
  language_code: string
  object_type: 'FILTER' | 'DOCUMENT_FORMAT' | 'ROLE' | 'SYSTEM_DESCRIPTION'
  object_key: string
  is_user_custom: boolean
  description: string
  updated_at: string
}

export interface BUAUpdateDescriptionsResponse {
  job_id?: string
  status?: string
  language_code: string
  overwrite_custom: boolean
  counts?: {
    to_create: number
    to_update_standard: number
    custom_preserved: number
    custom_to_overwrite: number
    total_catalog: number
  }
  preview?: Array<{
    object_type: string
    object_key: string
    current_description: string | null
    standard_description: string
    is_user_custom: boolean
    planned_action: string
  }>
  created?: number
  updated_standard?: number
  overwritten_custom?: number
  preserved_custom?: number
}

export interface BUAForeignKeysResult {
  job_id?: string
  status?: string
  scope_type: string
  target_code: string
  database_vendor: string
  total_expected: number
  present_count: number
  missing_count: number
  foreign_keys: Array<{
    model: string
    table_name: string
    column_name: string
    target_table: string
    target_column: string
    fk_present: boolean
    index_present: boolean
  }>
  missing_foreign_keys: Array<{
    model: string
    table_name: string
    column_name: string
    target_table: string
    target_column: string
  }>
  recreated?: string[]
  failed?: Array<Record<string, unknown>>
}

export interface ERPFunctionEntry {
  function_id: string
  name: string
  lookup_code: string
  aliases: string[]
  module: string
  navigation_group: string
  canonical_route: string
  required_permissions: string[]
  requires_bu_context: boolean
  is_active: boolean
  description: string
  show_in_sidebar: boolean
}

export interface LedgerBookSummary {
  id: string
  organization_id: string
  domain_id: string
  business_unit_id: string
  business_unit_code: string
  business_unit_name: string
  ledger_code: string
  ledger_name: string
  ledger_type: 'ACTUAL' | 'BUDGET'
  ledger_type_display: string
  description: string
  status: 'ACTIVE' | 'INACTIVE'
  status_display: string
  budget_label: {
    id: string
    label_code: string
    label_name: string
    description: string
  } | null
  assigned_purposes: string[]
  assigned_purpose_summary: string
  has_custom_setup: boolean
  transaction_count: number
  created_at: string
  updated_at: string
}

export interface LedgerBooksListResponse {
  business_unit?: {
    id: string
    code: string
    name: string
    organization_id: string
  }
  business_units?: Array<{
    id: string
    code: string
    name: string
    group_code: string
    group_type: BUAGroupType
    status: BUAConnectionStatus
  }>
  available_budget_codes: string[]
  results: LedgerBookSummary[]
}

export interface LedgerSetupFields {
  posting_control: 'OPEN' | 'CONTROLLED' | 'SUSPENDED'
  journal_numbering_prefix: string
  allow_provisional_postings: boolean
  require_balanced_journals: boolean
  period_restriction_mode: 'OPEN_PERIODS_ONLY' | 'ALLOW_FUTURE_PERIODS' | 'CLOSED'
  min_open_period: number | null
  max_open_period: number | null
  enforce_budget_check: boolean
  allow_manual_journals: boolean
  allow_import_postings: boolean
  require_reference: boolean
  require_description: boolean
  reporting_visibility: 'STANDARD' | 'CONSOLIDATION_INCLUDED' | 'EXCLUDED'
  custom_rules_json: Record<string, unknown>
}

export interface LedgerSetupBundle {
  business_unit_id: string
  business_unit_code: string
  bu_effective_max_periods: number
  bu_default: LedgerSetupFields & {
    id: string
    scope: string
    is_configured: boolean
    updated_at: string
  }
  ledger_override: (LedgerSetupFields & {
    id: string
    ledger_book_id: string
    ledger_code: string
    scope: string
    is_configured: boolean
    updated_at: string
  }) | null
  effective: LedgerSetupFields & {
    id: string
    scope: string
    is_configured: boolean
    inherited_from_bu_default: boolean
    updated_at: string
  }
}

export interface LedgerBookDetail {
  id: string
  organization_id: string
  domain_id: string
  business_unit_id: string
  business_unit_code: string
  business_unit_name: string
  ledger_code: string
  ledger_name: string
  ledger_type: 'ACTUAL' | 'BUDGET'
  ledger_type_display: string
  description: string
  status: 'ACTIVE' | 'INACTIVE'
  status_display: string
  assigned_purposes: string[]
  transaction_count: number
  budget_label: {
    id: string
    label_code: string
    label_name: string
    description: string
  } | null
  setup: LedgerSetupBundle
  setup_complete: boolean
  created_at: string
  updated_at: string
  audit_history: BUAAuditLogEntry[]
}

export interface BudgetLabelsResponse {
  business_unit_id: string
  business_unit_code: string
  available_budget_books: Array<{
    id: string
    ledger_code: string
    ledger_name: string
    status: 'ACTIVE' | 'INACTIVE'
    has_label: boolean
  }>
  results: Array<{
    id: string
    business_unit_id: string
    ledger_book_id: string
    ledger_code: string
    ledger_name: string
    ledger_status: 'ACTIVE' | 'INACTIVE'
    label_code: string
    label_name: string
    description: string
    updated_at: string
  }>
}

export interface LedgerAssignmentsResponse {
  business_unit_id: string
  business_unit_code: string
  business_unit_name: string
  primary_budget_ledger: string
  purchase_commitment_ledger: string
  expected_revenue_ledger: string
  slot_details: {
    primary_budget: { ledger_code: string; status: string; valid: boolean; warning: string; ledger_name?: string; budget_label?: string }
    purchase_commitment: { ledger_code: string; status: string; valid: boolean; warning: string; ledger_name?: string; budget_label?: string }
    expected_revenue: { ledger_code: string; status: string; valid: boolean; warning: string; ledger_name?: string; budget_label?: string }
  }
  eligible_budget_ledgers: Array<{
    id: string
    ledger_code: string
    ledger_name: string
    status: 'ACTIVE' | 'INACTIVE'
    label_code: string
    label_name: string
  }>
}

export type ReportModelCategory =
  | 'TRIAL_BALANCE'
  | 'INCOME_STATEMENT'
  | 'BALANCE_SHEET'
  | 'BUDGET_VARIANCE'
  | 'TRANSACTION_LISTING'
  | 'CUSTOM'

export interface ReportModelsContextResponse {
  domain_id: string
  business_unit_id: string | null
  business_unit_code: string | null
  results: Array<{
    id: string
    code: string
    name: string
    description: string
    report_category: ReportModelCategory
    report_category_display: string
    definition_json: Record<string, unknown>
    is_active: boolean
    attached_to_bu: boolean
    bu_enabled: boolean
    bu_is_default: boolean
    updated_at: string
  }>
}

export interface FilterDictionaryState {
  business_unit_id: string
  business_unit_code: string
  component_installed: boolean
  mandatory: boolean
  status: 'NOT_APPLICABLE' | 'PENDING' | 'IN_PROGRESS' | 'COMPLETED' | 'FAILED'
  status_display: string
  last_regenerated_at: string | null
  last_regenerated_by: string | null
  error_message: string
  attempt_count: number
}

export interface SetupReadinessTask {
  key: string
  title: string
  requirement: 'MANDATORY' | 'CONDITIONAL' | 'OPTIONAL'
  status: 'NOT_STARTED' | 'IN_PROGRESS' | 'COMPLETED' | 'OPTIONAL' | 'BLOCKED' | 'FAILED'
  detail: string
  function_code: string
  canonical_route: string
}

export interface SetupReadinessResponse {
  business_unit_id: string
  business_unit_code: string
  business_unit_name: string
  declared_setup_status: BUASetupStatus
  configuration_forms_saved: boolean
  configuration_ready: boolean
  operational_ready: boolean
  connection_status: BUAConnectionStatus
  sync_required: boolean
  pk1_component_installed: boolean
  summary_counts: {
    total: number
    completed: number
    in_progress: number
    not_started: number
    optional: number
    blocked: number
    failed: number
    mandatory_outstanding: number
  }
  readiness_domains: Record<string, { name: string; status: string }>
  tasks: SetupReadinessTask[]
}

export interface BUAReportPayload {
  report_title: string
  generated_at: string
  generated_by: string
  scope_type: 'DOMAIN' | 'GROUP' | 'BUSINESS_UNIT'
  scope_label: string
  organization: { id: string; code: string; name: string }
  domain: {
    id: string
    code: string
    name: string
    status: string
    sync_required: boolean
    active_operators: number
    language: string
  }
  summary: {
    group_count: number
    business_unit_count: number
    live_units: number
    store_units: number
    online_units: number
    sync_needed_units: number
  }
  groups: Array<{
    id: string
    code: string
    name: string
    group_type: BUAGroupType
    group_type_display: string
    status: BUAConnectionStatus
    status_display: string
    authorized_unit_count: number
    total_unit_count: number
    max_business_units: number
    sync_required: boolean
    active_operators: number
    ssc_active: boolean
    language_description: string
    last_action_code: string
    last_action_at: string | null
  }>
  business_units: Array<{
    id: string
    code: string
    name: string
    description: string
    lookup_code: string
    group_code: string
    group_name: string
    group_type: BUAGroupType
    group_type_display: string
    status: BUAConnectionStatus
    status_display: string
    setup_status: BUASetupStatus
    setup_status_display: string
    sync_required: boolean
    archive_designation: string
    active_operators: number
    ssc_active: boolean
    ssc_connectivity: string
    data_access_group: string
    language_code: string
    language_description: string
    pivot_currency: string
    v1_currency_code: string
    v1_balancing: string
    v2_post_rule: string
    v3_summary: string
    v4_enabled: boolean
    v5_enabled: boolean
    memo_enabled: boolean
    effective_max_periods: number
    primary_budget_ledger: string
    purchase_commitment_ledger: string
    expected_revenue_ledger: string
    active_ledgers: string
    report_models: string
    payment_drive_path: string
    last_action_code: string
    last_action_at: string | null
  }>
}
