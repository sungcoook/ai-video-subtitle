package daemon.com.util;

import java.text.SimpleDateFormat;
import java.util.Calendar;

public class DateUtil {

    public static String getTime() {
        Calendar cal = Calendar.getInstance();
        String time = new SimpleDateFormat("yyyyMMddHHmmss").format(cal.getTime());
        
        return time;
    }
    
    public static String getDatetime() {
        Calendar cal = Calendar.getInstance();
        String datetime = new SimpleDateFormat("yyyy-MM-dd HH:mm:ss").format(cal.getTime());
        return datetime; 
    }
    
}
