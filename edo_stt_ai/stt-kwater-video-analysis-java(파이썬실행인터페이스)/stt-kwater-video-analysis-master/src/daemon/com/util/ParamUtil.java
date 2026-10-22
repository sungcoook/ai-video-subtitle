package daemon.com.util;

import java.util.ArrayList;
import java.util.StringTokenizer;

public class ParamUtil {

    /**
     * 파라메터 값을 구분자 (',')로 나누어 구분한 값이 "key=value" 형태로 되어있을 경우 key에 해당하는 value 값을 돌려준다.
     * 
     * @param params
     * @param key
     * @return
     */
    public static String getParam(String params, String key) {
        String value = "";
        String[] pList = delimString(params, ",");

        String[] param = null;
        for (int i = 0; i < pList.length; i++) {
            param = delimString(pList[i], "=");
            
            if (param.length == 2) {
                if (key.equals(param[0])) {
                    value = param[1];
                    break;
                }
            }
        }
        
        return value;
    }

    /**
     * 문자열을 구분자로 나누어 배열로 돌려준다.
     * 
     * @param str
     * @param delim
     * @return
     */
    public static String[] delimString(String str, String delim) {
        ArrayList arr = new ArrayList();
        StringTokenizer st = new StringTokenizer(str, delim);

        while (st.hasMoreTokens()) {
            arr.add(st.nextToken());
        }

        return (String[]) arr.toArray(new String[1]);
    }
    
}
