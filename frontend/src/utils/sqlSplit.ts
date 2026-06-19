/** 按分号拆分 SQL，忽略字符串/反引号/行注释内的分号 */
export function splitSqlStatements(sql: string): string[] {
  const stmts: string[] = []
  let current = ''
  let inSingle = false
  let inDouble = false
  let inBacktick = false
  let inLineComment = false

  for (let i = 0; i < sql.length; i++) {
    const c = sql[i]
    const next = sql[i + 1]
    const prev = sql[i - 1]

    if (inLineComment) {
      current += c
      if (c === '\n') inLineComment = false
      continue
    }

    if (!inSingle && !inDouble && !inBacktick && c === '-' && next === '-') {
      inLineComment = true
      current += c
      continue
    }

    if (c === "'" && !inDouble && !inBacktick && prev !== '\\') inSingle = !inSingle
    else if (c === '"' && !inSingle && !inBacktick && prev !== '\\') inDouble = !inDouble
    else if (c === '`' && !inSingle && !inDouble) inBacktick = !inBacktick

    if (c === ';' && !inSingle && !inDouble && !inBacktick) {
      const t = current.trim()
      if (t) stmts.push(t)
      current = ''
    } else {
      current += c
    }
  }
  const tail = current.trim()
  if (tail) stmts.push(tail)
  return stmts
}

const SQL_KEYWORDS = new Set([
  'SELECT', 'FROM', 'WHERE', 'AND', 'OR', 'NOT', 'IN', 'LIKE', 'BETWEEN',
  'JOIN', 'LEFT', 'RIGHT', 'INNER', 'OUTER', 'ON', 'AS', 'ORDER', 'BY',
  'GROUP', 'HAVING', 'LIMIT', 'OFFSET', 'INSERT', 'INTO', 'VALUES', 'UPDATE',
  'SET', 'DELETE', 'CREATE', 'ALTER', 'DROP', 'TABLE', 'INDEX', 'VIEW',
  'DATABASE', 'SCHEMA', 'IF', 'EXISTS', 'NULL', 'IS', 'DISTINCT', 'UNION',
  'ALL', 'CASE', 'WHEN', 'THEN', 'ELSE', 'END', 'ASC', 'DESC', 'PRIMARY',
  'KEY', 'FOREIGN', 'REFERENCES', 'DEFAULT', 'AUTO_INCREMENT', 'SHOW',
  'DESCRIBE', 'EXPLAIN', 'WITH', 'RECURSIVE',
])

/** 简易 SQL 格式化：关键字大写 + 换行（单条） */
export function formatSqlBasic(sql: string): string {
  return sql
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/(\b[\w`]+\b)/gi, (word) => {
      const upper = word.toUpperCase()
      return SQL_KEYWORDS.has(upper) ? upper : word
    })
    .replace(/\s*,\s*/g, ',\n  ')
    .replace(/\b(SELECT|FROM|WHERE|JOIN|LEFT JOIN|RIGHT JOIN|INNER JOIN|ORDER BY|GROUP BY|HAVING|LIMIT|SET|VALUES|INSERT INTO|UPDATE|DELETE FROM)\b/gi, '\n$1')
    .replace(/;\s*/g, ';\n')
    .replace(/^\n+/, '')
    .trim()
}

/** 多语句分别格式化后用空行连接 */
export function formatSqlStatements(sql: string): string {
  const parts = splitSqlStatements(sql)
  if (!parts.length) return ''
  return parts.map((p) => formatSqlBasic(p)).join(';\n\n')
}

function stripSqlComments(sql: string): string {
  return sql
    .replace(/\/\*[\s\S]*?\*\//g, ' ')
    .replace(/--[^\n]*/g, ' ')
    .trim()
}

function sqlFirstKeyword(sql: string): string {
  const parts = stripSqlComments(sql).split(/\s+/).filter(Boolean)
  return parts[0]?.toUpperCase() ?? ''
}

const DML_STARTERS = new Set(['INSERT', 'UPDATE', 'DELETE', 'REPLACE'])

/** 是否为增删改语句（INSERT/UPDATE/DELETE/REPLACE） */
export function isDmlStatement(sql: string): boolean {
  return DML_STARTERS.has(sqlFirstKeyword(sql))
}

/** 是否包含 DELETE 语句 */
export function isDeleteStatement(sql: string): boolean {
  return sqlFirstKeyword(sql) === 'DELETE'
}

export function statementsIncludeDml(statements: string[]): boolean {
  return statements.some(isDmlStatement)
}

export function collectDeleteStatements(statements: string[]): string[] {
  return statements.filter(isDeleteStatement)
}
