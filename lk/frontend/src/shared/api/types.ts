import type { components } from './schema'

type Schemas = components['schemas']

export type OpaqueId = Schemas['OpaqueId']
export type NonEmptyStr = Schemas['NonEmptyStr']
export type Count = Schemas['Count']
export type Effect = Schemas['Effect']
export type AuditReason = Schemas['AuditReason']
export type Permission = Schemas['Permission']
export type PermissionEffects = Partial<Record<Permission, Effect>>
export type Login = Schemas['Login']
export type ChangePassword = Schemas['ChangePassword']
export type ChatWrite = Schemas['ChatWrite']
export type AutoModel = Schemas['AutoModel']
export type RequiredModel = Schemas['RequiredModel']
export type SendMessage = Schemas['SendMessage']
export type UserCreate = Schemas['UserCreate']
export type UserUpdate = Schemas['UserUpdate']
export type PasswordReset = Schemas['PasswordReset']
export type RoleWrite = Omit<Schemas['RoleWrite'], 'permissions'> & {
  permissions: PermissionEffects
}
export type Override = Omit<Schemas['Override'], 'permissions'> & { permissions: PermissionEffects }
export type OverrideList = Omit<Schemas['OverrideList'], 'items'> & { items: Override[] }
export type ErrorBody = Schemas['ErrorBody']
export type ErrorEnvelope = Schemas['ErrorEnvelope']
export type CsrfToken = Schemas['CsrfToken']
export type User = Schemas['User']
export type Role = Omit<Schemas['Role'], 'permissions'> & { permissions: PermissionEffects }
export type PermissionCatalog = Schemas['PermissionCatalog']
export type Model = Schemas['Model']
export type ModelCatalog = Schemas['ModelCatalog']
export type Chat = Schemas['Chat']
export type ChatMessage = Schemas['ChatMessage']
export type Attachment = Schemas['Attachment']
export type Usage = Schemas['Usage']
export type Pending = Schemas['Pending']
export type Done = Schemas['Done']
export type Blocked = Schemas['Blocked']
export type Failed = Schemas['Failed']
export type Result = Schemas['Result']
export type UsageSummary = Schemas['UsageSummary']
export type UsageGroup = Schemas['UsageGroup']
export type Alert = Schemas['Alert']
export type AuditEntry = Schemas['AuditEntry']
export type Health = Schemas['Health']
