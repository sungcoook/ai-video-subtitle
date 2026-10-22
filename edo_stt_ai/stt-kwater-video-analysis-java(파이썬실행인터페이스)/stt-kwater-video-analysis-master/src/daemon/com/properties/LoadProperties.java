package daemon.com.properties;

import java.io.FileInputStream;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.nio.file.Paths;
import java.util.Properties;

public class LoadProperties {

    private static String properties = "./config/config.properties";

    public static String STT_ROOT_PATH;
    public static String STT_RESULT_PATH;
    public static String WEB_ROOT_PATH;
    public static String THUMNAIL_NUM;

    public static String STT_CMD;
    public static String STT_KEY;
    public static String STT_LANGGRAPH;
    public static String STT_WHISPER;
    public static String STT_LLM;
    public static String STT_CORRECTION;
    public static String STT_FORCE_AUDIO;
    public static String STT_DEBUG;
    public static String GENERATE_TIME_OUT;
    public static String MAX_RECONVERSION_ATTEMPTS;

    public static String REQUEST_THREAD_COUNT;
    public static String RESULT_THREAD_COUNT;
    public static String COUNT_ONCE;
    public static String START_INTERVAL;
    public static String WAIT_INTERVAL;

    public static String MONITOR_INTERVAL;
    public static String MONITOR_PROCESSES;

    // 공통 유틸 메서드
    private static String requireString(String key) throws Exception {
        String value = getProperties(key);
        if (value == null || value.isEmpty()) {
            System.out.printf("config/config.properties : %s is empty.%n", key);
            throw new Exception();
        }
        return value;
    }

    private static int requireInt(String key) throws Exception {
        String value = requireString(key);
        try {
            return Integer.parseInt(value);
        } catch (NumberFormatException e) {
            System.out.printf("config/config.properties : %s is not valid (Only number).%n", key);
            throw new Exception();
        }
    }

    public static void init() throws Exception {
    	String currentPath = Paths.get("").toAbsolutePath().toString();
    	System.out.println("------------------------------------------------------------");
        System.out.println("    Current Path: " + currentPath);
        System.out.println("------------------------------------------------------------");

        // 문자열만 필요한 값
        STT_ROOT_PATH     = requireString("STT_ROOT_PATH");
        STT_RESULT_PATH   = requireString("STT_RESULT_PATH");
        WEB_ROOT_PATH     = requireString("WEB_ROOT_PATH");
        STT_CMD           = requireString("STT_CMD");
        STT_KEY           = requireString("STT_KEY");
        STT_DEBUG         = requireString("STT_DEBUG");
        MONITOR_PROCESSES = requireString("MONITOR_PROCESSES");

        // 숫자가 필요한 값
        THUMNAIL_NUM      = String.valueOf(requireInt("THUMNAIL_NUM"));
        STT_LANGGRAPH     = String.valueOf(requireInt("STT_LANGGRAPH"));
        STT_WHISPER       = String.valueOf(requireInt("STT_WHISPER"));
        STT_LLM           = String.valueOf(requireInt("STT_LLM"));
        STT_CORRECTION    = String.valueOf(requireInt("STT_CORRECTION"));
        STT_FORCE_AUDIO   = String.valueOf(requireInt("STT_FORCE_AUDIO"));
        GENERATE_TIME_OUT = String.valueOf(requireInt("GENERATE_TIME_OUT"));
        MAX_RECONVERSION_ATTEMPTS = String.valueOf(requireInt("MAX_RECONVERSION_ATTEMPTS"));
        REQUEST_THREAD_COUNT = String.valueOf(requireInt("REQUEST_THREAD_COUNT"));
        RESULT_THREAD_COUNT  = String.valueOf(requireInt("RESULT_THREAD_COUNT"));
        COUNT_ONCE        = String.valueOf(requireInt("COUNT_ONCE"));
        START_INTERVAL    = String.valueOf(requireInt("START_INTERVAL"));
        WAIT_INTERVAL     = String.valueOf(requireInt("WAIT_INTERVAL"));
        MONITOR_INTERVAL  = String.valueOf(requireInt("MONITOR_INTERVAL"));
    }

    private static String getProperties(String key) {
        String rtnStr = "";

        Properties prop = new Properties();
        try {
            prop.load(new FileInputStream(properties));

            rtnStr = prop.getProperty(key);

            if (rtnStr != null) {
                rtnStr = rtnStr.trim();
            } else {
                rtnStr = "";
            }
        } catch (FileNotFoundException ex) {
            System.out.println("환경파일을 찾을 수 없습니다.");
        } catch (IOException ex) {
            System.out.println("환경파일을 읽어들일 수 없습니다.");
        } catch (Exception ex) {
            System.out.println("환경파일을 읽기중에 오류가 발생하였습니다.");
        } finally {
            if (prop == null) {
                prop = null;
            }
        }

        return rtnStr;
    }

}
