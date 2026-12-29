// 中国大陆 · 国务院办公厅部分节假日安排。日期是本地日历日，范围表示假期，不推断节日本日。
const holidays = new Map();

function addHoliday(year, name, month, first, last, work = []) {
  const key = (m, d) => year + "-" + String(m).padStart(2, "0") + "-" + String(d).padStart(2, "0");
  const date = (m, d) => m + "月" + d + "日";
  const range = date(month, first) + (first === last ? "" : "至" + last + "日");
  const makeup = work.length ? work.map(([m, d]) => date(m, d)).join("、") + "调休上班" : "无调休上班";
  const details = range + "放假，" + makeup;
  for (let day = first; day <= last; day++) {
    holidays.set(key(month, day), { name, details, mark: "休" });
  }
  for (const [m, d] of work) {
    holidays.set(key(m, d), { name, details, mark: "班" });
  }
}

// 2026 https://www.beijing.gov.cn/fuwu/bmfw/sy/jrts/202511/t20251104_4258838.html
addHoliday(2026, "元旦", 1, 1, 3, [[1, 4]]);
addHoliday(2026, "春节", 2, 15, 23, [[2, 14], [2, 28]]);
addHoliday(2026, "清明节", 4, 4, 6);
addHoliday(2026, "劳动节", 5, 1, 5, [[5, 9]]);
addHoliday(2026, "端午节", 6, 19, 21);
addHoliday(2026, "中秋节", 9, 25, 27);
addHoliday(2026, "国庆节", 10, 1, 7, [[9, 20], [10, 10]]);

// 2027 https://gaj.wuhan.gov.cn/jmzx/gwyxx/202611/t20261106_2875651.html
addHoliday(2027, "元旦", 1, 1, 3);
addHoliday(2027, "春节", 2, 5, 13, [[1, 31], [2, 14]]);
addHoliday(2027, "清明节", 4, 3, 5);
addHoliday(2027, "劳动节", 5, 1, 5, [[5, 8]]);
addHoliday(2027, "端午节", 6, 9, 9);
addHoliday(2027, "中秋节", 9, 15, 15);
addHoliday(2027, "国庆节", 10, 1, 7, [[9, 26], [10, 9]]);
