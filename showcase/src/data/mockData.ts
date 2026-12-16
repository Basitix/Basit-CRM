/**
 * 100% synthetic demonstration data for بسيط CRM (Basit CRM).
 * Consistent across every scene. Zero real customer, phone, credential, or production data.
 */

export const DEMO_USER = {
  code: "A001",
  displayName: "كريم المنشاوي",
  displayNameEn: "Karim El-Menshawy",
  roleLabel: "المالك",
  initials: "كم",
  supportPhone: "+20 100 000 0000",
};

export interface DemoProperty {
  code: string;
  title: string;
  type: string;
  transaction: "بيع" | "إيجار";
  priceLabel: string;
  priceNum: number;
  area: string;
  pricePerMeter: string;
  bedrooms: number;
  bathrooms: number;
  city: string;
  address: string;
  status: "published" | "draft" | "incomplete";
  statusLabel: string;
  availability: "متاح" | "محجوز";
  inventoryName: string;
  inventoryColor: string;
  aiEnabled: boolean;
  updatedAt: string;
  accentThumb: string;
  adSnippet: string;
}

export const DEMO_PROPERTIES: DemoProperty[] = [
  {
    code: "AAA-000001",
    title: "شقة 3 غرف مشمسة — التجمع الخامس",
    type: "شقة",
    transaction: "بيع",
    priceLabel: "5,200,000 ج.م",
    priceNum: 5200000,
    area: "185 م²",
    pricePerMeter: "28,108 ج.م/م²",
    bedrooms: 3,
    bathrooms: 2,
    city: "القاهرة",
    address: "القاهرة الجديدة، التجمع الخامس، الحي الخامس",
    status: "published",
    statusLabel: "منشور",
    availability: "متاح",
    inventoryName: "شقق القاهرة الجديدة",
    inventoryColor: "#7b7eff",
    aiEnabled: true,
    updatedAt: "منذ ساعتين",
    accentThumb: "linear-gradient(135deg, #27294a 0%, #4b4efc 100%)",
    adSnippet: "للبيع شقة 185 م² بالتجمع الخامس — 3 غرف و2 حمام، مقدم 15% وتقسيط 7 سنوات. السعر: 5,200,000 ج.م | كود: AAA-000001",
  },
  {
    code: "AAA-000002",
    title: "فيلا مستقلة بحديقة — الشيخ زايد",
    type: "فيلا",
    transaction: "بيع",
    priceLabel: "14,800,000 ج.م",
    priceNum: 14800000,
    area: "360 م²",
    pricePerMeter: "41,111 ج.م/م²",
    bedrooms: 4,
    bathrooms: 4,
    city: "الجيزة",
    address: "الشيخ زايد، الكمبوند الغربي",
    status: "published",
    statusLabel: "منشور",
    availability: "متاح",
    inventoryName: "فيلات مميزة",
    inventoryColor: "#1f7a5a",
    aiEnabled: true,
    updatedAt: "منذ 5 ساعات",
    accentThumb: "linear-gradient(135deg, #163a2e 0%, #34d399 100%)",
    adSnippet: "فيلا مستقلة 360 م² بحديقة خاصة في الشيخ زايد — استلام 2026. السعر: 14,800,000 ج.م | كود: AAA-000002",
  },
  {
    code: "AAA-000003",
    title: "دوبلكس مودرن مفروش — دجلة المعادي",
    type: "دوبلكس",
    transaction: "إيجار",
    priceLabel: "42,000 ج.م/شهر",
    priceNum: 42000,
    area: "160 م²",
    pricePerMeter: "262 ج.م/م²",
    bedrooms: 2,
    bathrooms: 2,
    city: "القاهرة",
    address: "المعادي، دجلة، شارع هادئ",
    status: "published",
    statusLabel: "منشور",
    availability: "متاح",
    inventoryName: "دوبلكسات المعادي",
    inventoryColor: "#cf9a4b",
    aiEnabled: true,
    updatedAt: "أمس",
    accentThumb: "linear-gradient(135deg, #3c2e16 0%, #cf9a4b 100%)",
    adSnippet: "للإيجار بدجلة المعادي — دوبلكس 160 م² مفروش بالكامل قرب المدارس الدولية. 42,000 ج.م شهرياً | كود: AAA-000003",
  },
  {
    code: "AAA-000004",
    title: "مكتب إداري متشطب — مدينة نصر",
    type: "مكتب إداري",
    transaction: "بيع",
    priceLabel: "3,950,000 ج.م",
    priceNum: 3950000,
    area: "115 م²",
    pricePerMeter: "34,347 ج.م/م²",
    bedrooms: 0,
    bathrooms: 1,
    city: "القاهرة",
    address: "مدينة نصر، عباس العقاد",
    status: "draft",
    statusLabel: "مسودة",
    availability: "محجوز",
    inventoryName: "وحدات تجارية",
    inventoryColor: "#6c92c9",
    aiEnabled: false,
    updatedAt: "منذ يومين",
    accentThumb: "linear-gradient(135deg, #1d2d45 0%, #6c92c9 100%)",
    adSnippet: "مكتب إداري 115 م² متشطب بالكامل بعباس العقاد — 3 غرف زجاجية واستقبال. 3,950,000 ج.م | كود: AAA-000004",
  },
  {
    code: "AAA-000005",
    title: "بنتهاوس بروف مفتوح — مدينتي",
    type: "بنتهاوس",
    transaction: "بيع",
    priceLabel: "6,750,000 ج.م",
    priceNum: 6750000,
    area: "220 م²",
    pricePerMeter: "30,681 ج.م/م²",
    bedrooms: 3,
    bathrooms: 3,
    city: "القاهرة",
    address: "القاهرة الجديدة، مدينتي، B11",
    status: "published",
    statusLabel: "منشور",
    availability: "متاح",
    inventoryName: "شقق القاهرة الجديدة",
    inventoryColor: "#7b7eff",
    aiEnabled: true,
    updatedAt: "منذ 3 أيام",
    accentThumb: "linear-gradient(135deg, #2d1e42 0%, #a855f7 100%)",
    adSnippet: "بنتهاوس 220 م² بمدينتي B11 بإطلالة مفتوحة على الحديقة المركزية | كود: AAA-000005",
  },
];

export const AI_PARSED_NEW_PROPERTY: DemoProperty = {
  code: "AAA-000006",
  title: "شقة 210 م² بحري — اللوتس الجديدة",
  type: "شقة",
  transaction: "بيع",
  priceLabel: "5,850,000 ج.م",
  priceNum: 5850000,
  area: "210 م²",
  pricePerMeter: "27,857 ج.م/م²",
  bedrooms: 3,
  bathrooms: 3,
  city: "القاهرة",
  address: "القاهرة الجديدة، اللوتس الجنوبية",
  status: "published",
  statusLabel: "منشور",
  availability: "متاح",
  inventoryName: "شقق القاهرة الجديدة",
  inventoryColor: "#7b7eff",
  aiEnabled: true,
  updatedAt: "الآن",
  accentThumb: "linear-gradient(135deg, #232655 0%, #7b7eff 100%)",
  adSnippet: "شقة 210 م² بحري باللوتس الجنوبية — 3 غرف و3 حمام، مقدم 15% وتقسيط 6 سنوات | كود: AAA-000006",
};

export interface DemoAgent {
  code: string;
  name: string;
  initials: string;
  role: string;
  connected: boolean;
  incoming: number;
  replied: number;
  medianLatency: string;
  unread: number;
  responseRate: number;
  peoplePerDay: string;
}

export const DEMO_AGENTS: DemoAgent[] = [
  {
    code: "A002",
    name: "نادية منصور",
    initials: "نم",
    role: "وكيل أول",
    connected: true,
    incoming: 86,
    replied: 82,
    medianLatency: "2 د 45 ث",
    unread: 1,
    responseRate: 95.3,
    peoplePerDay: "12.4",
  },
  {
    code: "A003",
    name: "طارق السيد",
    initials: "طس",
    role: "وكيل مبيعات",
    connected: true,
    incoming: 62,
    replied: 57,
    medianLatency: "3 د 55 ث",
    unread: 2,
    responseRate: 91.9,
    peoplePerDay: "9.1",
  },
  {
    code: "A004",
    name: "سلمى كريم",
    initials: "سك",
    role: "وكيل مبيعات",
    connected: true,
    incoming: 54,
    replied: 45,
    medianLatency: "5 د 10 ث",
    unread: 3,
    responseRate: 83.3,
    peoplePerDay: "7.8",
  },
  {
    code: "A005",
    name: "عمر الشريف",
    initials: "عش",
    role: "وكيل مبيعات",
    connected: false,
    incoming: 31,
    replied: 21,
    medianLatency: "8 د 20 ث",
    unread: 5,
    responseRate: 67.7,
    peoplePerDay: "4.6",
  },
];

export const AGENT_TIMELINE_POINTS = [
  { label: "18 نوف", incoming: 10, replies: 9, campaign: 4 },
  { label: "20 نوف", incoming: 14, replies: 13, campaign: 6 },
  { label: "22 نوف", incoming: 11, replies: 11, campaign: 5 },
  { label: "24 نوف", incoming: 19, replies: 18, campaign: 11 },
  { label: "26 نوف", incoming: 16, replies: 15, campaign: 9 },
  { label: "28 نوف", incoming: 23, replies: 22, campaign: 14 },
  { label: "30 نوف", incoming: 21, replies: 20, campaign: 12 },
  { label: "2 ديس", incoming: 26, replies: 25, campaign: 16 },
];

export interface DemoClient {
  id: number;
  name: string;
  initials: string;
  phone: string;
  ownerAgent: string;
  ownerCode: string;
  waitlistStatus: "fulfilled" | "active" | "none";
  waitlistText: string;
  firstContact: string;
  lastMessage: string;
  viewings: number;
  hasConflict: boolean;
  conflictAgent?: string;
}

export const DEMO_CLIENTS: DemoClient[] = [
  {
    id: 101,
    name: "حسام فتحي",
    initials: "حف",
    phone: "+20 100 000 0101",
    ownerAgent: "نادية منصور",
    ownerCode: "A002",
    waitlistStatus: "fulfilled",
    waitlistText: "تطابق جديد (AAA-000001)",
    firstContact: "12 نوفمبر",
    lastMessage: "منذ 18 دقيقة",
    viewings: 1,
    hasConflict: false,
  },
  {
    id: 102,
    name: "منى عبدالرحمن",
    initials: "مع",
    phone: "+20 100 000 0102",
    ownerAgent: "نادية منصور",
    ownerCode: "A002",
    waitlistStatus: "active",
    waitlistText: "فيلا الشيخ زايد · 8–10 مليون",
    firstContact: "19 نوفمبر",
    lastMessage: "منذ ساعتين",
    viewings: 0,
    hasConflict: true,
    conflictAgent: "طارق السيد",
  },
  {
    id: 103,
    name: "يوسف نبيل",
    initials: "ين",
    phone: "+20 100 000 0103",
    ownerAgent: "طارق السيد",
    ownerCode: "A003",
    waitlistStatus: "none",
    waitlistText: "—",
    firstContact: "25 نوفمبر",
    lastMessage: "منذ 5 ساعات",
    viewings: 1,
    hasConflict: false,
  },
  {
    id: 104,
    name: "داليا محمود",
    initials: "دم",
    phone: "+20 100 000 0104",
    ownerAgent: "سلمى كريم",
    ownerCode: "A004",
    waitlistStatus: "fulfilled",
    waitlistText: "تطابق جديد (AAA-000003)",
    firstContact: "28 نوفمبر",
    lastMessage: "أمس",
    viewings: 2,
    hasConflict: false,
  },
];

export const DEMO_INVENTORIES = [
  {
    code: "AAB",
    name: "شقق القاهرة الجديدة",
    color: "#7b7eff",
    entries: 18,
    account: "A001",
    meta: "التجمع الخامس · اللوتس · مدينتي",
  },
  {
    code: "AAC",
    name: "فيلات الشيخ زايد المميزة",
    color: "#1f7a5a",
    entries: 11,
    account: "A002",
    meta: "فيلات مستقلة وتوين هاوس",
  },
  {
    code: "AAD",
    name: "دوبلكسات وإيجارات المعادي",
    color: "#cf9a4b",
    entries: 9,
    account: "A003",
    meta: "مفروش ونصف مفروش — دجلة",
  },
  {
    code: "AAE",
    name: "وحدات إدارية وتجارية",
    color: "#6c92c9",
    entries: 7,
    account: "A001",
    meta: "مدينة نصر · شارع التسعين",
  },
];

export const DEMO_AUDIT_ROWS = [
  { time: "10:42 ص", by: "A001", action: "نشر عقار للفريق", record: "AAA-000006", details: "ظهور لـ 4 وكلاء · تفعيل الرد الذكي" },
  { time: "10:15 ص", by: "A002", action: "موافقة على رد الذكاء الاصطناعي", record: "WA-501", details: "إرسال تفاصيل AAA-000001 للعميل حسام فتحي" },
  { time: "09:50 ص", by: "A001", action: "إسناد دفعة عقارات", record: "BATCH-101", details: "حملة التجمع الخامس ← نادية منصور (أسبوع)" },
  { time: "09:22 ص", by: "A001", action: "حل تعارض عميل", record: "CL-102", details: "تثبيت ملكية منى عبدالرحمن لصالح A002" },
  { time: "08:40 ص", by: "A001", action: "إنشاء حساب وكيل", record: "A006", details: "صلاحيات واتساب + مخزون المقر + المعاينات" },
];
