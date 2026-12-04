export function trimStackPaths(stack: string): string { const keepFileName = (token: string): string => { const parts = token.split(/[\\/]/).filter(Boolean)
    return parts.length ? parts[parts.length - 1] : token }
  return stack .replace(/https?:\/\/[^\s)]+/g, keepFileName) .replace(/(?:[A-Za-z]:[\\/]|\/)[^\s()]+/g, keepFileName) }
