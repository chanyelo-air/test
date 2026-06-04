/** 角色权限配置页分组结构（数据由后端 /rbac/permission-nav-groups 提供） */

export interface PermissionNavLabel {
  name?: string
  description?: string
}

export interface PermissionNavChild {
  title: string
  codes: string[]
  labels?: Record<string, PermissionNavLabel>
}

export interface PermissionNavGroup {
  key: string
  title: string
  codes?: string[]
  children?: PermissionNavChild[]
}

export function collectGroupCodes(group: PermissionNavGroup): string[] {
  if (group.codes?.length) return group.codes
  return group.children?.flatMap((c) => c.codes) || []
}

export function collectChildCodes(child: PermissionNavChild): string[] {
  return child.codes
}
