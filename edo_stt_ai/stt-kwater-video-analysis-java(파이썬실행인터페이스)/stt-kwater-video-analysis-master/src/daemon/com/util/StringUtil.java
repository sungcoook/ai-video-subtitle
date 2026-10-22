package daemon.com.util;

import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Base64;
import java.util.List;

public class StringUtil {

    /**
     * @desc 값이 존재하면서 최대 허용범위가 넘지 않는지 체크한다.
     *
     * @param szValue
     *            해당 값
     * @param nMaxSize
     *            최대 허용 범위
     * @return
     */
    public static boolean isNullOver(String szValue, int nMaxSize) {
        boolean bReturnValue = true;
        bReturnValue = isNull(szValue);
        if (bReturnValue) {
            bReturnValue = isOverMaxSize(szValue, nMaxSize);
        } else {
            bReturnValue = false;
        }

        return bReturnValue;
    }

    /**
     *
     * @desc 값이 존재할 경우 최대 허용범위가 넘지 않는지 체크한다.
     * @param szValue
     * @param nMaxSize
     * @return
     */
    public static boolean checkOverMaxSize(String szValue, int nMaxSize) {
        boolean bReturnValue = true;

        if (isNull(szValue)) {
            bReturnValue = isOverMaxSize(szValue, nMaxSize);
        }

        return bReturnValue;
    }

    /**
     * @desc 해당 값의 존재 여부를 체크한다.
     * @param szValue
     *            체크대상 존재여부
     * @return boolean 존재여부
     */
    public static boolean isNull(String szValue) {
        boolean bReturnValue = true;

        if (szValue == "" || szValue.equals(null) || szValue.length() == 0) {
            bReturnValue = false;
        }

        return bReturnValue;
    }

    /**
     * @desc 해당 값의 최대 허용 자리수를 초과하였는 여부를 체크한다.
     * @param szValue
     *            체크대상 값
     * @param nMaxSize
     *            최대 허용 자리수
     * @return boolean 초과여부
     */
    public static boolean isOverMaxSize(String szValue, int nMaxSize) {
        boolean bReturnValue = true;

        int nSize = szValue.length();
        if (nSize > nMaxSize) {
            bReturnValue = false;
        }

        return bReturnValue;
    }

    /**
     * @desc 해당 값의 사이즈가 허용 사이즈와 같은지 여부를 체크한다.
     * @param szValue
     * @param nCheckSize
     * @return
     */
    public static boolean isCheckSize(String szValue, int nCheckSize) {
        boolean bReturnValue = false;

        int nSize = szValue.length();
        if (nSize == nCheckSize) {
            bReturnValue = true;
        }

        return bReturnValue;
    }

    /**
     * 년월일 사이에 '-' 넣어서 변환 (수정 최영림)
     */
    public String dateDash(String date) {
        String newDate = "";

        if (date == null) {
            return date;
        }

        if (!date.equals("")) {
            if (date.length() == 8) {
                newDate = date.substring(0, 4) + "-" + date.substring(4, 6) + "-" + date.substring(6, 8);
            }
        }

        return newDate;
    }

    /**
     * 입력값이 null,"","null" 인경우 ""로 리턴
     *
     * @param s
     *            입력문자열
     * @return
     */
    public static final String nullToNull(String s) {
        if (s != null && !s.equals("") && !s.equals("null")) {
            return s;
        } else {
            return "";
        }
    }

    /**
     * 입력값이 숫자값인지 체크
     *
     * @param input
     *            입력값
     * @return
     */
    public static boolean isNumCheck(String input) {
        String chars = "0123456789";

        if (input == null) {
            return false;
        }

        if ("".equals(input)) {
            return false;
        }

        for (int inx = 0; inx < input.length(); inx++) {
            if (chars.indexOf(input.charAt(inx)) == -1) {
                return false;
            }
        }

        return true;
    }

    /**
     * 날짜유효성체크(년도:YYYY)
     *
     * @param input
     * @return
     */
    public static boolean isDateY(String input) {
        boolean numCheck = false;

        numCheck = isNumCheck(input);
        if (numCheck == true) {
            return input.length() == 4 ? true : false;
        } else {
            return false;
        }
    }

    /**
     * 날짜 체크 (날짜:YYYYMMDD)
     *
     * @param input
     * @return
     */
    public static boolean isDateYMD(String input) {
        boolean numCheck = false;
        int year = 0; // 년
        String month = ""; // 월
        String day = ""; // 일

        numCheck = isNumCheck(input);
        if (numCheck == true) {
            if (input.length() == 8) {
                month = input.substring(4, 6);
                if (Integer.parseInt(month) >= 1 && Integer.parseInt(month) <= 12) {
                    day = input.substring(6, 8);

                    if (month.equals("01") || month.equals("03") || month.equals("05") || month.equals("07") || month.equals("08") || month.equals("10") || month.equals("12")) {
                        return Integer.parseInt(day) <= 31 ? true : false;
                    } else if (month.equals("04") || month.equals("06") || month.equals("09") || month.equals("11")) {
                        return Integer.parseInt(day) <= 30 ? true : false;
                    } else {
                        // 2월인경우
                        year = Integer.parseInt(input.substring(0, 4));

                        // 윤년 체크(2월에 날짜가 29일 윤년일때)
                        if (((year % 4 == 0) && (year % 100 != 0)) || (year % 400 == 0)) {
                            return Integer.parseInt(day) <= 29 ? true : false;
                        } else {
                            return Integer.parseInt(day) <= 28 ? true : false;
                        }
                    }
                } else {
                    return false;
                }
            } else {
                return false;
            }
        } else {
            return false;
        }
    }

    /**
     * 날짜 체크 (날짜시간:YYYYMMDDHHmm)
     *
     * @param input
     * @return
     */
    public static boolean isDateYMDhmi(String input) {
        boolean numCheck = false;
        boolean ymdCheck = false;
        int hh = 0; // 시
        int mm = 0; // 분

        numCheck = isNumCheck(input);
        if (numCheck == true) {
            if (input.length() == 12) {
                ymdCheck = isDateYMD(input.substring(0, 8));
                if (ymdCheck == true) {
                    hh = Integer.parseInt(input.substring(8, 10));
                    if (hh >= 0 && hh < 24) { // 시간
                        mm = Integer.parseInt(input.substring(10, 12));
                        return mm >= 0 && mm < 60 ? true : false;
                    } else {
                        return false;
                    }
                } else {
                    return false;
                }
            } else {
                return false;
            }
        } else {
            return false;
        }
    }

    /**
     * 입력값이 해당 리스트에 존재하는지 확인
     *
     * @param input
     *            입력값
     * @param checkList
     *            확인할 목록
     * @return 존재하면 true, 존재하지 않으면 false
     */
    public static boolean isEquals(String input, List checkList) {
        if (input == null) {
            return false;
        }

        for (int i = 0; i < checkList.size(); i++) {
            if (input.equals(checkList.get(i))) {
                return true;
            }
        }

        return false;
    }

    /**
     * 입력값이 해당 사이즈가 되도록 좌측을 주어진 문자로 채운다.
     *
     * @param input
     *            입력값
     * @param pad
     *            채울문자
     * @param size
     * @return
     */
    public static String lpad(String input, char pad, int size) {
        String output = input;
        if (input == null) {
            return null;
        }

        if (input.length() < size) {
            for (int i = input.length(); i < size; i++) {
                output = pad + output;
            }
        }

        return output;
    }

    /**
     * 입력값이 해당 사이즈가 되도록 우측을 주어진 문자로 채운다.
     *
     * @param input
     *            입력값
     * @param pad
     *            채울문자
     * @param size
     * @return
     */
    public static String rpad(String input, char pad, int size) {
        String output = input;
        if (input == null) {
            return null;
        }

        if (input.length() < size) {
            for (int i = input.length(); i < size; i++) {
                output = output + pad;
            }
        }

        return output;
    }

    /**
     * 입력값을 HTML 태그에서 사용가능한 값으로 변환하여 돌려준다.
     *
     * @param str
     * @return
     */
    public static String changeHtmlTag(String str) {
        str = str.replaceAll("&", "&amp;");
        str = str.replaceAll("'", "&#39;");
        str = str.replaceAll("\"", "&quot;");
        str = str.replaceAll("<", "&lt;");
        str = str.replaceAll(">", "&gt;");

        return str;
    }

    /**
     * 입력값에 포함되었는 줄바꿈문자를 16진수 (0x03 0x02) 값으로 변환하여 돌려준다.
     *
     * @param value
     * @return
     */
    public static String changeNewLine(String str) {
        if (str == null) {
            return null;
        }

        char ch1 = 0x03;
        char ch2 = 0x02;
        String nline = String.valueOf(ch1) + String.valueOf(ch2);

        str = str.replaceAll("\r\n", nline);
        str = str.replaceAll("\r", nline);
        str = str.replaceAll("\n", nline);

        return str;
    }

    /**
     * 입력값을 주어진 자릿수로 자른다.
     *
     * @param str
     * @return
     */
    public static String substr(String str, int length) {
        if (str == null) {
            return "";
        } else if (str.length() <= length) {
            return str;
        } else {
            return str.substring(0, length);
        }
    }

    /**
     * 주어진 문자배열을 정렬하여 돌려준다.
     *
     * @param strList
     * @return
     */
    public static List sortStrList(List strList) {
        List rtnList = new ArrayList();
        String str[] = new String[strList.size()];

        for (int i = 0; i < strList.size(); i++) {
            str[i] = (String) strList.get(i);
        }

        Arrays.sort(str);

        for (int i = 0; i < str.length; i++) {
            rtnList.add(str[i]);
        }

        return rtnList;
    }

    public static String encrypt(String string) {
        try {
            if (string == null) {
                return "";
            }

            MessageDigest digester = MessageDigest.getInstance("SHA-256");
            digester.reset();
            digester.update(string.getBytes());
            byte[] hash = digester.digest();

            Base64.Encoder encoder = Base64.getEncoder();

            return encoder.encodeToString(hash);
        } catch (Exception e) {
            return null;
        }
    }

    public static String makeAuthKey(String string) {
        String encString = encrypt(string);

        StringBuilder sbAuthKey = new StringBuilder();
        char chr;
        for (int i = 0; i < encString.length(); i++) {
            chr = encString.charAt(i);

            if (chr >= 0x61 && chr <= 0x7A) {
                sbAuthKey.append(chr);
            } else if (chr >=0x41 && chr <= 0x5A) {
                sbAuthKey.append(chr);
            } else if (chr >= 0x30 && chr <= 0x39) {
                sbAuthKey.append(chr);
            }
        }

        return sbAuthKey.toString();
    }

}