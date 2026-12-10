// Prototype 用的假資料，之後會改成後端回傳

export type View = "chat" | "landing" | "home" | "compare" | "route" | "about";

export const IMAGES = {
  upload:
    "https://images.pexels.com/photos/4208390/pexels-photo-4208390.jpeg?auto=compress&cs=tinysrgb&h=650&w=940",
  modern:
    "https://images.pexels.com/photos/298842/pexels-photo-298842.jpeg?auto=compress&cs=tinysrgb&h=650&w=940",
  bedroom:
    "https://images.pexels.com/photos/5404925/pexels-photo-5404925.jpeg?auto=compress&cs=tinysrgb&h=650&w=940",
  window:
    "https://images.pexels.com/photos/5404920/pexels-photo-5404920.jpeg?auto=compress&cs=tinysrgb&h=650&w=940",
};

export type Listing = {
  title: string;
  address: string;
  rent: string;
  total: string;
  image: string;
  tag: string;
  distance: string;
  score: string;
};

export const LISTINGS: Listing[] = [
  {
    title: "採光一房・景美河岸旁",
    address: "台北市文山區景文街",
    rent: "18,500",
    total: "21,180",
    image: IMAGES.modern,
    tag: "最接近預算",
    distance: "景美站 6 分鐘",
    score: "92",
  },
  {
    title: "木質暖宅・近政大商圈",
    address: "台北市文山區指南路二段",
    rent: "16,800",
    total: "19,960",
    image: IMAGES.bedroom,
    tag: "生活機能佳",
    distance: "政大站 8 分鐘",
    score: "87",
  },
  {
    title: "高樓層陽台套房",
    address: "台北市文山區興隆路三段",
    rent: "15,500",
    total: "18,250",
    image: IMAGES.window,
    tag: "通勤最省",
    distance: "萬芳醫院站 5 分鐘",
    score: "84",
  },
];
