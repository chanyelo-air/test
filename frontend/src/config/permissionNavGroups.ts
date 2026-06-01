/** 与左侧导航栏一致的权限分组（用于角色权限配置页） */

export interface PermissionNavChild {
  title: string
  codes: string[]
}

export interface PermissionNavGroup {
  key: string
  title: string
  codes?: string[]
  children?: PermissionNavChild[]
}

export const PERMISSION_NAV_GROUPS: PermissionNavGroup[] = [
  {
    key: 'dashboard',
    title: '总览',
    codes: ['dashboard:view'],
  },
  {
    key: 'cmdb',
    title: 'CMDB',
    children: [{ title: '资产目录', codes: ['cmdb:view', 'cmdb:manage'] }],
  },
  {
    key: 'secrets',
    title: '密钥中心',
    children: [
      { title: '凭证管理', codes: ['credential:view', 'credential:manage'] },
      { title: '仓库密钥', codes: ['registry:view', 'registry:manage'] },
    ],
  },
  {
    key: 'projects',
    title: '发布中心',
    children: [
      {
        title: '应用列表 / 任务配置',
        codes: ['app:view', 'app:manage'],
      },
      {
        title: '发布流水线',
        codes: ['pipeline:view', 'pipeline:deploy', 'pipeline:approve'],
      },
    ],
  },
  {
    key: 'ops',
    title: '作业平台',
    children: [
      { title: '批量作业', codes: ['job:view', 'job:execute'] },
      { title: 'Web 终端', codes: ['terminal:connect'] },
    ],
  },
  {
    key: 'security',
    title: '安全审计',
    children: [
      {
        title: '会话审计录像 / 危险命令规则',
        codes: ['security:view', 'security:manage'],
      },
    ],
  },
  {
    key: 'system',
    title: '系统管理',
    children: [
      { title: '用户管理', codes: ['user:view', 'user:manage'] },
      { title: '角色权限', codes: ['role:view', 'role:manage'] },
      {
        title: '全局配置（含项目配置）',
        codes: ['settings:view', 'settings:manage'],
      },
      { title: '资产授权', codes: ['asset_grant:view', 'asset_grant:manage'] },
      { title: '审计日志', codes: ['audit:view'] },
    ],
  },
]

/** 所有已知导航权限 code */
export const KNOWN_PERMISSION_CODES = new Set(
  PERMISSION_NAV_GROUPS.flatMap((g) => [
    ...(g.codes || []),
    ...(g.children?.flatMap((c) => c.codes) || []),
  ]),
)

export function collectGroupCodes(group: PermissionNavGroup): string[] {
  if (group.codes?.length) return group.codes
  return group.children?.flatMap((c) => c.codes) || []
}

export function collectChildCodes(child: PermissionNavChild): string[] {
  return child.codes
}
