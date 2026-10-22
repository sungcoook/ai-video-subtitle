package daemon.com.util;

import java.text.SimpleDateFormat;

public class Sync {

    private static String uniqueDate = "";

    public Sync() {
        super();
    }

    /**
     * Sync 를 유지하며 데이터 타임을 구해온다.
     *  - 2015.03.13 : 정보목록 파일 명명규직 변경으로 uniqueDate 를 14자리에서 12자리로 변경
     * @param type
     * @return
     */
    public synchronized static String getSyncDate(String type) {
        String tmpDate = uniqueDate;
        
        SimpleDateFormat formatter = null;
        while(tmpDate.equals(uniqueDate)) {
        	formatter = new SimpleDateFormat("yyyyMMddHHmm");
            tmpDate = formatter.format(new java.util.Date());
        }
        
        uniqueDate = tmpDate;
        
        return new StringBuffer().append(type).append(uniqueDate).toString();
    }
    
}
