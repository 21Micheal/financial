from django.contrib import admin

from .models import (
    AccountReference,
    AddressRecord,
    BUAAuditLog,
    BUAOperationJob,
    BusinessUnit,
    BusinessUnitAddressLink,
    BusinessUnitConfig,
    BusinessUnitGroup,
    BusinessUnitNameConfig,
    BusinessUnitOperationLock,
    BusinessUnitUserAccess,
    CurrencyCode,
    CurrencyDailyRate,
    CurrencyPeriodRate,
    DataAccessGroup,
    DataAccessGroupMember,
    Domain,
    FinancialCalendar,
    OperatorPreference,
    OperatorSession,
    PaymentMethod,
    PaymentTermsGroup,
)


@admin.register(Domain)
class DomainAdmin(admin.ModelAdmin):
    list_display = ["name", "organization", "code", "connection_status", "sync_required", "ssc_active"]
    search_fields = ["name", "code", "organization__name", "organization__code"]


@admin.register(BusinessUnitGroup)
class BusinessUnitGroupAdmin(admin.ModelAdmin):
    list_display = ["name", "code", "domain", "group_type", "connection_status", "sync_required", "ssc_active"]
    list_filter = ["group_type", "connection_status", "sync_required"]
    search_fields = ["name", "code", "domain__name"]


@admin.register(BusinessUnit)
class BusinessUnitAdmin(admin.ModelAdmin):
    list_display = [
        "code", "name", "group", "domain", "is_live_environment",
        "connection_status", "setup_status", "sync_required", "ssc_active",
    ]
    list_filter = ["is_live_environment", "connection_status", "setup_status", "sync_required"]
    search_fields = ["code", "name", "group__name", "domain__name"]


@admin.register(DataAccessGroup)
class DataAccessGroupAdmin(admin.ModelAdmin):
    list_display = ["code", "name", "domain", "is_active"]
    search_fields = ["code", "name", "domain__name"]


admin.site.register(DataAccessGroupMember)
admin.site.register(BusinessUnitUserAccess)
admin.site.register(FinancialCalendar)
admin.site.register(BusinessUnitConfig)
admin.site.register(CurrencyCode)
admin.site.register(CurrencyPeriodRate)
admin.site.register(CurrencyDailyRate)
admin.site.register(AccountReference)
admin.site.register(PaymentTermsGroup)
admin.site.register(PaymentMethod)
admin.site.register(AddressRecord)
admin.site.register(BusinessUnitNameConfig)
admin.site.register(BusinessUnitAddressLink)
admin.site.register(BusinessUnitOperationLock)
admin.site.register(BUAOperationJob)
admin.site.register(OperatorPreference)


@admin.register(OperatorSession)
class OperatorSessionAdmin(admin.ModelAdmin):
    list_display = ["user", "domain", "group", "business_unit", "session_scope", "is_active", "last_heartbeat_at"]
    list_filter = ["session_scope", "is_active"]


@admin.register(BUAAuditLog)
class BUAAuditLogAdmin(admin.ModelAdmin):
    list_display = ["occurred_at", "action_code", "entity_type", "entity_code", "operator_email", "result"]
    list_filter = ["entity_type", "result", "is_cross_organization"]
    readonly_fields = [f.name for f in BUAAuditLog._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
