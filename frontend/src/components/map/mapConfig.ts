// 底圖：OpenFreeMap（免費、免 token、向量圖磚含建物高度資料）
export const BASEMAP_STYLE = 'https://tiles.openfreemap.org/styles/liberty';

// 文山區（政大附近）
export const INITIAL_VIEW = {
  longitude: 121.5764,
  latitude: 24.9866,
  zoom: 14.5,
  pitch: 0,
  bearing: 0,
};

// 3D 地形用的高程圖磚（AWS Terrain Tiles，terrarium 編碼，免費）— 練習 7 使用
export const TERRAIN_DEM_TILES = [
  'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png',
];
