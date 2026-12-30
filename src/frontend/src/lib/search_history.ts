export function canRemember(q: string) {
  return !!q && !/(?:\d(?:[ -]?\d){3,}|验证码|动态码|校验码|口令|密码|\botp\b|token|password|secret|bearer|api[-_ ]?key|verification code|security code|passcode|one.time|[a-z0-9_-]{12,}\.[a-z0-9_-]+\.|[a-z0-9_-]{24,}|eyJ\S+\.)/i.test(q)
}
