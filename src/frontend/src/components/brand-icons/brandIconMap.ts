import type { SVGProps } from 'react'
import type { BrandType } from '../../store/accountIcon'
import { Icon126, Icon139, Icon163, Icon189, IconAliyun, IconDefaultMail, IconEnterprise, IconExchange, IconFoxmail, IconGmail, IconGoogle, IconIcloud, IconOutlook, IconProtonmail, IconQq, IconSina,
  IconSohu, IconYahoo, IconYandex, IconYeah, } from './BrandIcons'
export const BRAND_ICON_COMPONENTS: Record<BrandType, (props: SVGProps<SVGSVGElement>) => React.JSX.Element> = { '126': Icon126, '139': Icon139, '163': Icon163, '189': Icon189, 'aliyun': IconAliyun,
  'default-mail': IconDefaultMail, 'enterprise': IconEnterprise, 'exchange': IconExchange, 'foxmail': IconFoxmail, 'gmail': IconGmail, 'google': IconGoogle, 'icloud': IconIcloud,
  'outlook': IconOutlook, 'protonmail': IconProtonmail, 'qq': IconQq, 'sina': IconSina, 'sohu': IconSohu, 'yahoo': IconYahoo, 'yandex': IconYandex, 'yeah': IconYeah, 'generic': IconDefaultMail, }
