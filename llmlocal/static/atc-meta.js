/** Google Ads Transparency · 地区与投放平台元数据 */
const ATC_REGIONS = [
  { code: 'US', label: '美国 United States' },
  { code: 'DE', label: '德国 Germany' },
  { code: 'FR', label: '法国 France' },
  { code: 'GB', label: '英国 United Kingdom' },
  { code: 'CN', label: '中国 China' },
  { code: 'HK', label: '中国香港 Hong Kong' },
  { code: 'TW', label: '中国台湾 Taiwan' },
  { code: 'JP', label: '日本 Japan' },
  { code: 'KR', label: '韩国 South Korea' },
  { code: 'AU', label: '澳大利亚 Australia' },
  { code: 'CA', label: '加拿大 Canada' },
  { code: 'AF', label: '阿富汗 Afghanistan' },
  { code: 'AX', label: '奥兰群岛 Åland Islands' },
  { code: 'AL', label: '阿尔巴尼亚 Albania' },
  { code: 'DZ', label: '阿尔及利亚 Algeria' },
  { code: 'AS', label: '美属萨摩亚 American Samoa' },
  { code: 'AD', label: '安道尔 Andorra' },
  { code: 'AO', label: '安哥拉 Angola' },
  { code: 'AI', label: '安圭拉 Anguilla' },
  { code: 'AQ', label: '南极洲 Antarctica' },
  { code: 'AG', label: '安提瓜和巴布达 Antigua and Barbuda' },
  { code: 'AR', label: '阿根廷 Argentina' },
  { code: 'AM', label: '亚美尼亚 Armenia' },
  { code: 'AW', label: '阿鲁巴 Aruba' },
  { code: 'AT', label: '奥地利 Austria' },
  { code: 'AZ', label: '阿塞拜疆 Azerbaijan' },
  { code: 'BS', label: '巴哈马 Bahamas' },
  { code: 'BH', label: '巴林 Bahrain' },
  { code: 'BD', label: '孟加拉国 Bangladesh' },
  { code: 'BB', label: '巴巴多斯 Barbados' },
  { code: 'BY', label: '白俄罗斯 Belarus' },
  { code: 'BE', label: '比利时 Belgium' },
  { code: 'BZ', label: '伯利兹 Belize' },
  { code: 'BJ', label: '贝宁 Benin' },
  { code: 'BM', label: '百慕大 Bermuda' },
  { code: 'BT', label: '不丹 Bhutan' },
  { code: 'BO', label: '玻利维亚 Bolivia' },
  { code: 'BQ', label: '博内尔、圣尤斯特歇斯和萨巴 Bonaire' },
  { code: 'BA', label: '波斯尼亚和黑塞哥维那 Bosnia and Herzegovina' },
  { code: 'BW', label: '博茨瓦纳 Botswana' },
  { code: 'BV', label: '布韦岛 Bouvet Island' },
  { code: 'BR', label: '巴西 Brazil' },
  { code: 'IO', label: '英属印度洋领地 British Indian Ocean Territory' },
  { code: 'BN', label: '文莱 Brunei' },
  { code: 'BG', label: '保加利亚 Bulgaria' },
  { code: 'BF', label: '布基纳法索 Burkina Faso' },
  { code: 'BI', label: '布隆迪 Burundi' },
  { code: 'CV', label: '佛得角 Cabo Verde' },
  { code: 'KH', label: '柬埔寨 Cambodia' },
  { code: 'CM', label: '喀麦隆 Cameroon' },
  { code: 'KY', label: '开曼群岛 Cayman Islands' },
  { code: 'CF', label: '中非共和国 Central African Republic' },
  { code: 'TD', label: '乍得 Chad' },
  { code: 'CL', label: '智利 Chile' },
  { code: 'CX', label: '圣诞岛 Christmas Island' },
  { code: 'CC', label: '科科斯群岛 Cocos Islands' },
  { code: 'CO', label: '哥伦比亚 Colombia' },
  { code: 'KM', label: '科摩罗 Comoros' },
  { code: 'CG', label: '刚果共和国 Congo' },
  { code: 'CD', label: '刚果民主共和国 DR Congo' },
  { code: 'CK', label: '库克群岛 Cook Islands' },
  { code: 'CR', label: '哥斯达黎加 Costa Rica' },
  { code: 'CI', label: '科特迪瓦 Côte d\'Ivoire' },
  { code: 'HR', label: '克罗地亚 Croatia' },
  { code: 'CU', label: '古巴 Cuba' },
  { code: 'CW', label: '库拉索 Curaçao' },
  { code: 'CY', label: '塞浦路斯 Cyprus' },
  { code: 'CZ', label: '捷克 Czechia' },
  { code: 'DK', label: '丹麦 Denmark' },
  { code: 'DJ', label: '吉布提 Djibouti' },
  { code: 'DM', label: '多米尼克 Dominica' },
  { code: 'DO', label: '多米尼加 Dominican Republic' },
  { code: 'EC', label: '厄瓜多尔 Ecuador' },
  { code: 'EG', label: '埃及 Egypt' },
  { code: 'SV', label: '萨尔瓦多 El Salvador' },
  { code: 'GQ', label: '赤道几内亚 Equatorial Guinea' },
  { code: 'ER', label: '厄立特里亚 Eritrea' },
  { code: 'EE', label: '爱沙尼亚 Estonia' },
  { code: 'SZ', label: '斯威士兰 Eswatini' },
  { code: 'ET', label: '埃塞俄比亚 Ethiopia' },
  { code: 'FK', label: '福克兰群岛 Falkland Islands' },
  { code: 'FO', label: '法罗群岛 Faroe Islands' },
  { code: 'FJ', label: '斐济 Fiji' },
  { code: 'FI', label: '芬兰 Finland' },
  { code: 'GF', label: '法属圭亚那 French Guiana' },
  { code: 'PF', label: '法属波利尼西亚 French Polynesia' },
  { code: 'TF', label: '法属南部领地 French Southern Territories' },
  { code: 'GA', label: '加蓬 Gabon' },
  { code: 'GM', label: '冈比亚 Gambia' },
  { code: 'GE', label: '格鲁吉亚 Georgia' },
  { code: 'GH', label: '加纳 Ghana' },
  { code: 'GI', label: '直布罗陀 Gibraltar' },
  { code: 'GR', label: '希腊 Greece' },
  { code: 'GL', label: '格陵兰 Greenland' },
  { code: 'GD', label: '格林纳达 Grenada' },
  { code: 'GP', label: '瓜德罗普 Guadeloupe' },
  { code: 'GU', label: '关岛 Guam' },
  { code: 'GT', label: '危地马拉 Guatemala' },
  { code: 'GG', label: '根西 Guernsey' },
  { code: 'GN', label: '几内亚 Guinea' },
  { code: 'GW', label: '几内亚比绍 Guinea-Bissau' },
  { code: 'GY', label: '圭亚那 Guyana' },
  { code: 'HT', label: '海地 Haiti' },
  { code: 'HM', label: '赫德岛和麦克唐纳群岛 Heard Island and McDonald Islands' },
  { code: 'VA', label: '梵蒂冈 Vatican City' },
  { code: 'HN', label: '洪都拉斯 Honduras' },
  { code: 'HU', label: '匈牙利 Hungary' },
  { code: 'IS', label: '冰岛 Iceland' },
  { code: 'IN', label: '印度 India' },
  { code: 'ID', label: '印度尼西亚 Indonesia' },
  { code: 'IR', label: '伊朗 Iran' },
  { code: 'IQ', label: '伊拉克 Iraq' },
  { code: 'IE', label: '爱尔兰 Ireland' },
  { code: 'IM', label: '马恩岛 Isle of Man' },
  { code: 'IL', label: '以色列 Israel' },
  { code: 'IT', label: '意大利 Italy' },
  { code: 'JM', label: '牙买加 Jamaica' },
  { code: 'JE', label: '泽西 Jersey' },
  { code: 'JO', label: '约旦 Jordan' },
  { code: 'KZ', label: '哈萨克斯坦 Kazakhstan' },
  { code: 'KE', label: '肯尼亚 Kenya' },
  { code: 'KI', label: '基里巴斯 Kiribati' },
  { code: 'KP', label: '朝鲜 North Korea' },
  { code: 'KW', label: '科威特 Kuwait' },
  { code: 'KG', label: '吉尔吉斯斯坦 Kyrgyzstan' },
  { code: 'LA', label: '老挝 Laos' },
  { code: 'LV', label: '拉脱维亚 Latvia' },
  { code: 'LB', label: '黎巴嫩 Lebanon' },
  { code: 'LS', label: '莱索托 Lesotho' },
  { code: 'LR', label: '利比里亚 Liberia' },
  { code: 'LY', label: '利比亚 Libya' },
  { code: 'LI', label: '列支敦士登 Liechtenstein' },
  { code: 'LT', label: '立陶宛 Lithuania' },
  { code: 'LU', label: '卢森堡 Luxembourg' },
  { code: 'MO', label: '中国澳门 Macao' },
  { code: 'MG', label: '马达加斯加 Madagascar' },
  { code: 'MW', label: '马拉维 Malawi' },
  { code: 'MY', label: '马来西亚 Malaysia' },
  { code: 'MV', label: '马尔代夫 Maldives' },
  { code: 'ML', label: '马里 Mali' },
  { code: 'MT', label: '马耳他 Malta' },
  { code: 'MH', label: '马绍尔群岛 Marshall Islands' },
  { code: 'MQ', label: '马提尼克 Martinique' },
  { code: 'MR', label: '毛里塔尼亚 Mauritania' },
  { code: 'MU', label: '毛里求斯 Mauritius' },
  { code: 'YT', label: '马约特 Mayotte' },
  { code: 'MX', label: '墨西哥 Mexico' },
  { code: 'FM', label: '密克罗尼西亚 Micronesia' },
  { code: 'MD', label: '摩尔多瓦 Moldova' },
  { code: 'MC', label: '摩纳哥 Monaco' },
  { code: 'MN', label: '蒙古 Mongolia' },
  { code: 'ME', label: '黑山 Montenegro' },
  { code: 'MS', label: '蒙特塞拉特 Montserrat' },
  { code: 'MA', label: '摩洛哥 Morocco' },
  { code: 'MZ', label: '莫桑比克 Mozambique' },
  { code: 'MM', label: '缅甸 Myanmar' },
  { code: 'NA', label: '纳米比亚 Namibia' },
  { code: 'NR', label: '瑙鲁 Nauru' },
  { code: 'NP', label: '尼泊尔 Nepal' },
  { code: 'NL', label: '荷兰 Netherlands' },
  { code: 'NC', label: '新喀里多尼亚 New Caledonia' },
  { code: 'NZ', label: '新西兰 New Zealand' },
  { code: 'NI', label: '尼加拉瓜 Nicaragua' },
  { code: 'NE', label: '尼日尔 Niger' },
  { code: 'NG', label: '尼日利亚 Nigeria' },
  { code: 'NU', label: '纽埃 Niue' },
  { code: 'NF', label: '诺福克岛 Norfolk Island' },
  { code: 'MK', label: '北马其顿 North Macedonia' },
  { code: 'MP', label: '北马里亚纳群岛 Northern Mariana Islands' },
  { code: 'NO', label: '挪威 Norway' },
  { code: 'OM', label: '阿曼 Oman' },
  { code: 'PK', label: '巴基斯坦 Pakistan' },
  { code: 'PW', label: '帕劳 Palau' },
  { code: 'PS', label: '巴勒斯坦 Palestine' },
  { code: 'PA', label: '巴拿马 Panama' },
  { code: 'PG', label: '巴布亚新几内亚 Papua New Guinea' },
  { code: 'PY', label: '巴拉圭 Paraguay' },
  { code: 'PE', label: '秘鲁 Peru' },
  { code: 'PH', label: '菲律宾 Philippines' },
  { code: 'PN', label: '皮特凯恩 Pitcairn' },
  { code: 'PL', label: '波兰 Poland' },
  { code: 'PT', label: '葡萄牙 Portugal' },
  { code: 'PR', label: '波多黎各 Puerto Rico' },
  { code: 'QA', label: '卡塔尔 Qatar' },
  { code: 'RE', label: '留尼汪 Réunion' },
  { code: 'RO', label: '罗马尼亚 Romania' },
  { code: 'RU', label: '俄罗斯 Russia' },
  { code: 'RW', label: '卢旺达 Rwanda' },
  { code: 'BL', label: '圣巴泰勒米 Saint Barthélemy' },
  { code: 'SH', label: '圣赫勒拿 Saint Helena' },
  { code: 'KN', label: '圣基茨和尼维斯 Saint Kitts and Nevis' },
  { code: 'LC', label: '圣卢西亚 Saint Lucia' },
  { code: 'MF', label: '圣马丁 Saint Martin' },
  { code: 'PM', label: '圣皮埃尔和密克隆 Saint Pierre and Miquelon' },
  { code: 'VC', label: '圣文森特和格林纳丁斯 Saint Vincent and the Grenadines' },
  { code: 'WS', label: '萨摩亚 Samoa' },
  { code: 'SM', label: '圣马力诺 San Marino' },
  { code: 'ST', label: '圣多美和普林西比 São Tomé and Príncipe' },
  { code: 'SA', label: '沙特阿拉伯 Saudi Arabia' },
  { code: 'SN', label: '塞内加尔 Senegal' },
  { code: 'RS', label: '塞尔维亚 Serbia' },
  { code: 'SC', label: '塞舌尔 Seychelles' },
  { code: 'SL', label: '塞拉利昂 Sierra Leone' },
  { code: 'SG', label: '新加坡 Singapore' },
  { code: 'SX', label: '圣马丁 Sint Maarten' },
  { code: 'SK', label: '斯洛伐克 Slovakia' },
  { code: 'SI', label: '斯洛文尼亚 Slovenia' },
  { code: 'SB', label: '所罗门群岛 Solomon Islands' },
  { code: 'SO', label: '索马里 Somalia' },
  { code: 'ZA', label: '南非 South Africa' },
  { code: 'GS', label: '南乔治亚和南桑威奇群岛 South Georgia' },
  { code: 'SS', label: '南苏丹 South Sudan' },
  { code: 'ES', label: '西班牙 Spain' },
  { code: 'LK', label: '斯里兰卡 Sri Lanka' },
  { code: 'SD', label: '苏丹 Sudan' },
  { code: 'SR', label: '苏里南 Suriname' },
  { code: 'SJ', label: '斯瓦尔巴和扬马延 Svalbard and Jan Mayen' },
  { code: 'SE', label: '瑞典 Sweden' },
  { code: 'CH', label: '瑞士 Switzerland' },
  { code: 'SY', label: '叙利亚 Syria' },
  { code: 'TJ', label: '塔吉克斯坦 Tajikistan' },
  { code: 'TZ', label: '坦桑尼亚 Tanzania' },
  { code: 'TH', label: '泰国 Thailand' },
  { code: 'TL', label: '东帝汶 Timor-Leste' },
  { code: 'TG', label: '多哥 Togo' },
  { code: 'TK', label: '托克劳 Tokelau' },
  { code: 'TO', label: '汤加 Tonga' },
  { code: 'TT', label: '特立尼达和多巴哥 Trinidad and Tobago' },
  { code: 'TN', label: '突尼斯 Tunisia' },
  { code: 'TR', label: '土耳其 Türkiye' },
  { code: 'TM', label: '土库曼斯坦 Turkmenistan' },
  { code: 'TC', label: '特克斯和凯科斯群岛 Turks and Caicos Islands' },
  { code: 'TV', label: '图瓦卢 Tuvalu' },
  { code: 'UG', label: '乌干达 Uganda' },
  { code: 'UA', label: '乌克兰 Ukraine' },
  { code: 'AE', label: '阿联酋 United Arab Emirates' },
  { code: 'UM', label: '美国本土外小岛屿 U.S. Outlying Islands' },
  { code: 'UY', label: '乌拉圭 Uruguay' },
  { code: 'UZ', label: '乌兹别克斯坦 Uzbekistan' },
  { code: 'VU', label: '瓦努阿图 Vanuatu' },
  { code: 'VE', label: '委内瑞拉 Venezuela' },
  { code: 'VN', label: '越南 Vietnam' },
  { code: 'VG', label: '英属维尔京群岛 British Virgin Islands' },
  { code: 'VI', label: '美属维尔京群岛 U.S. Virgin Islands' },
  { code: 'WF', label: '瓦利斯和富图纳 Wallis and Futuna' },
  { code: 'EH', label: '西撒哈拉 Western Sahara' },
  { code: 'YE', label: '也门 Yemen' },
  { code: 'ZM', label: '赞比亚 Zambia' },
  { code: 'ZW', label: '津巴布韦 Zimbabwe' }
];

const ATC_PLATFORMS = [
  { code: '', label: '全部平台 All' },
  { code: 'SEARCH', label: 'Google 搜索 SEARCH' },
  { code: 'SHOPPING', label: 'Google 购物 SHOPPING' },
  { code: 'YOUTUBE', label: 'YouTube YOUTUBE' },
  { code: 'MAPS', label: 'Google 地图 MAPS' },
  { code: 'PLAY', label: 'Google Play PLAY' }
];

const ATC_PLATFORM_CODES = ATC_PLATFORMS.filter(p => p.code).map(p => p.code);

const ATC_FORMATS = [
  { code: '', label: '全部类型 All' },
  { code: 'VIDEO', label: 'VIDEO · 视频' },
  { code: 'IMAGE', label: 'IMAGE · 图片' },
  { code: 'TEXT', label: 'TEXT · 文字' }
];

/** 分格式矩阵扫描用（不含「全部」） */
const ATC_FORMAT_CODES = ATC_FORMATS.filter(f => f.code).map(f => f.code);

function atcRegionLabel(code) {
  return ATC_REGIONS.find(r => r.code === code)?.label || code || '—';
}

function atcPlatformLabel(code) {
  if (!code) return '全部平台';
  return ATC_PLATFORMS.find(p => p.code === code)?.label || code;
}

function atcFormatLabel(code) {
  if (!code) return '全部';
  return ATC_FORMATS.find(f => f.code === code)?.label || code;
}

const ATC_DATE_PRESETS = [
  { id: 'today', label: '今天' },
  { id: 'yesterday', label: '昨天' },
  { id: 'last7', label: '过去 7 天' },
  { id: 'last15', label: '过去 15 天' },
  { id: 'last30', label: '过去 30 天' },
  { id: 'custom', label: '自定义' }
];

function atcTodayDate() {
  return new Date();
}

function atcFormatDateIso(d) {
  const dt = d instanceof Date ? d : new Date(d);
  const y = dt.getFullYear();
  const m = String(dt.getMonth() + 1).padStart(2, '0');
  const day = String(dt.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

function atcFormatDateZh(iso) {
  if (!iso) return '—';
  const [y, m, d] = iso.split('-').map(Number);
  if (!y || !m || !d) return iso;
  return `${y}年${m}月${d}日`;
}

function atcAddDays(base, days) {
  const d = base instanceof Date ? new Date(base) : new Date(base);
  d.setDate(d.getDate() + days);
  return d;
}

function atcDatePresetLabel(presetId) {
  return ATC_DATE_PRESETS.find(p => p.id === presetId)?.label || presetId || '—';
}

/** 含今天：过去 N 天 → start = today-(N-1) */
function resolveAtcDateRange(preset, customStart, customEnd) {
  const today = atcTodayDate();
  const todayIso = atcFormatDateIso(today);
  switch (preset) {
    case 'today':
      return { preset, startDate: todayIso, endDate: todayIso };
    case 'yesterday': {
      const y = atcFormatDateIso(atcAddDays(today, -1));
      return { preset, startDate: y, endDate: y };
    }
    case 'last7':
      return { preset, startDate: atcFormatDateIso(atcAddDays(today, -6)), endDate: todayIso };
    case 'last15':
      return { preset, startDate: atcFormatDateIso(atcAddDays(today, -14)), endDate: todayIso };
    case 'last30':
      return { preset, startDate: atcFormatDateIso(atcAddDays(today, -29)), endDate: todayIso };
    case 'custom':
      if (customStart && customEnd) return { preset, startDate: customStart, endDate: customEnd };
      return null;
    default:
      return null;
  }
}

function atcDateRangeSummary(range) {
  if (!range?.startDate || !range?.endDate) return '未设置';
  if (range.startDate === range.endDate) {
    if (range.preset === 'today') return `今天 (${range.startDate})`;
    if (range.preset === 'yesterday') return `昨天 (${range.startDate})`;
    return range.startDate;
  }
  if (range.preset && range.preset !== 'custom') {
    return `${atcDatePresetLabel(range.preset)} (${range.startDate} ~ ${range.endDate})`;
  }
  return `${range.startDate} ~ ${range.endDate}`;
}

function buildAtcPageUrl(domain, region, platform, dateOpts) {
  const u = new URL('https://adstransparency.google.com/');
  u.searchParams.set('region', (region || 'US').toUpperCase());
  u.searchParams.set('domain', String(domain || '').trim().toLowerCase().replace(/^www\./, ''));
  if (platform) u.searchParams.set('platform', platform.toUpperCase());
  const opts = dateOpts && typeof dateOpts === 'object' ? dateOpts : {};
  const startDate = opts.startDate || opts.start;
  const endDate = opts.endDate || opts.end;
  if (startDate) u.searchParams.set('start-date', startDate);
  if (endDate) u.searchParams.set('end-date', endDate);
  const fmt = String(opts.format || '').trim().toUpperCase();
  if (fmt) u.searchParams.set('format', fmt);
  return u.toString();
}
