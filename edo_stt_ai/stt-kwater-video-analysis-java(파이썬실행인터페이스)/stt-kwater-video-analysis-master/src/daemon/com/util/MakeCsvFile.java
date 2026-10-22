package daemon.com.util;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;

public class MakeCsvFile {

    private final String SEP_META_INFO = "|";
    private final String SEP_FILE_INFO = ":";
    private final String SEP_NEW_LINE = "\n";

    private FileOutputStream raf;
    private String targetFile = "";

    /**
     * 연계규격에 따른 필터링
     * 
     * 데이터에 있는 정보를 치환한다. ("|" -> "#$" , ":" -> "#%")
     */
    private String changeInfoSep(String str) {
        str = str.replaceAll("\\|", "\\#\\$");
        str = str.replaceAll("\\:", "\\#\\%");

        return str;
    }

    public String getTargetFile() {
        return targetFile;
    }

    public void setTargetFile(String targetFile) {
        this.targetFile = targetFile;
    }

    /**
     * 정보 파일작성
     */
    public void writeInfo(String str) {
        if (str == null) {
            str = "";
        }
        
        str = changeInfoSep(str);

        print(str);
    }

    /**
     * 기록물정보 파일작성
     * 
     * @param str
     */
    public void writeMetaInfo(String str) {
        if (str == null) {
            str = "";
        }
        
        str = changeInfoSep(str);
        str = str + SEP_META_INFO;

        print(str);
    }

    /**
     * 원문파일정보 파일작성
     * 
     * @param str
     */
    public void writeFileInfo(String str) {
        if (str == null) {
            str = "";
        }
        
        str = changeInfoSep(str);
        str = str + SEP_FILE_INFO;

        print(str);
    }

    /**
     * 기록물정보 파일작성
     */
    public void writeMetaSep() {
        print(SEP_META_INFO);
    }

    /**
     * 원문파일정보 파일작성
     */
    public void writeFileSep() {
        print(SEP_FILE_INFO);
    }

    /**
     * 줄바꿈
     */
    public void writeNewLine() {
        print(SEP_NEW_LINE);
    }

    /**
     * 파일작성
     */
    private void print(String strMsg) {
        try {
            if (!new File(new File(targetFile).getParent()).exists()) {
                new File(new File(targetFile).getParent()).mkdirs();
            }

            raf = new FileOutputStream(targetFile, true);

            byte[] byteData = strMsg.getBytes();
            raf.write(byteData);

            raf.flush();
            raf.close();
        } catch (Exception e) {
            e.printStackTrace();
        } finally {
            if (null != raf) {
                try {
                    raf.close();
                } catch (IOException e1) {
                }
            }
        }
    }
    
}