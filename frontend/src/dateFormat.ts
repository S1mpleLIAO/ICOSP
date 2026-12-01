const dates = new Intl.DateTimeFormat('zh-CN',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false})
export function moment(value: string | null) { return value ? dates.format(new Date(value)) : '—' }
