/** 拼类名：过滤掉 false / null / undefined，其余按顺序拼接。
 *  组件里统一用它，保证外部传入的 className 永远排在最后（覆盖优先）。 */
export type ClassValue = string | false | null | undefined;

export function cn(...parts: ClassValue[]): string {
  let out = "";
  for (const p of parts) {
    if (!p) continue;
    out = out ? out + " " + p : p;
  }
  return out;
}
