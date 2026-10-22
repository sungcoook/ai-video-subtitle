package daemon.com.util;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.util.ArrayList;
import java.util.List;

public class SystemMonitorUtil {

    private static final boolean IS_WINDOWS = System.getProperty("os.name").toLowerCase().contains("win");

    /** 프로세스별 CPU 사용률 (%) */
    public static float getProcessCpuUsage(String processName) {
        try {
            Process proc;
            if (IS_WINDOWS) {
                // tasklist와 findstr 조합
                proc = new ProcessBuilder("cmd.exe", "/c",
                        "wmic process where \"name='" + processName + "'\" get PercentProcessorTime /value").start();
            } else {
                // top으로 특정 프로세스의 CPU 조회
                proc = new ProcessBuilder("bash", "-c",
                        "ps -C " + processName + " -o %cpu= | awk '{sum+=$1} END {print sum}'").start();
            }
            BufferedReader reader = new BufferedReader(new InputStreamReader(proc.getInputStream()));
            String line = reader.readLine();
            if (line == null || line.isEmpty()) return 0f;

            String value = line.replaceAll("[^0-9.]", "");
            return value.isEmpty() ? 0f : Float.parseFloat(value);
        } catch (Exception e) {
            return 0f;
        }
    }

    /** 프로세스별 메모리 사용량 (MB) */
    public static float getProcessMemoryUsageMb(String processName) {
        try {
            Process proc;
            if (IS_WINDOWS) {
                proc = new ProcessBuilder("cmd.exe", "/c",
                        "wmic process where \"name='" + processName + "'\" get WorkingSetSize /value").start();
            } else {
                proc = new ProcessBuilder("bash", "-c",
                        "ps -C " + processName + " -o rss= | awk '{sum+=$1} END {print sum/1024}'").start();
            }

            BufferedReader reader = new BufferedReader(new InputStreamReader(proc.getInputStream()));
            String line = reader.readLine();
            if (line == null || line.isEmpty()) return 0f;

            String value = line.replaceAll("[^0-9.]", "");
            return value.isEmpty() ? 0f : Float.parseFloat(value) / (IS_WINDOWS ? 1024f * 1024f : 1f);
        } catch (Exception e) {
            return 0f;
        }
    }

    /** 프로세스별 디스크 사용량 (MB, 단순 접근 기준) */
    public static float getProcessDiskUsageMb(String processName) {
        try {
            if (IS_WINDOWS) {
                // 윈도우에서는 직접 측정 어려움 — N/A 처리
                return 0f;
            } else {
                Process proc = new ProcessBuilder("bash", "-c",
                        "du -sm /proc/$(pgrep -f " + processName + " | head -1) 2>/dev/null | awk '{print $1}'").start();
                BufferedReader reader = new BufferedReader(new InputStreamReader(proc.getInputStream()));
                String line = reader.readLine();
                return (line == null || line.isEmpty()) ? 0f : Float.parseFloat(line.trim());
            }
        } catch (Exception e) {
            return 0f;
        }
    }

    public static String getGpuUsageInfo() {
        StringBuilder gpuUsageBuilder = new StringBuilder();
        try {
            ProcessBuilder pb;

            if (IS_WINDOWS) {
                // 윈도우용 명령어
                pb = new ProcessBuilder(
                    "cmd.exe", "/c",
                    "nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader,nounits"
                );
            } else {
                // 리눅스/유닉스용 명령어
                pb = new ProcessBuilder(
                    "bash", "-c",
                    "nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader,nounits"
                );
            }

            Process proc = pb.start();
            BufferedReader reader = new BufferedReader(new InputStreamReader(proc.getInputStream()));
            String line;
            while ((line = reader.readLine()) != null) {
                line = line.trim();

                // "12, 868" → ["12", "868"]
                String[] parts = line.split(",");
                if (parts.length >= 2) {
                    String gpu = parts[0].trim();
                    String mem = parts[1].trim();
                    gpuUsageBuilder.append(String.format("%s%%, %sMB | ", gpu, mem));
                }
            }

            int exitCode = proc.waitFor();
            if (exitCode != 0 && gpuUsageBuilder.length() == 0) {
                gpuUsageBuilder.append("N/A");
            }

        } catch (Exception e) {
            gpuUsageBuilder.append("N/A");
        }

        return gpuUsageBuilder.toString().trim();
    }


    /** GPU 목록 [index, usage %, mem(MB)] */
    public static List<float[]> getAllGpuUsage() {
        List<float[]> list = new ArrayList<>();
        try {
            Process proc;
            if (IS_WINDOWS) {
                // Windows에서도 nvidia-smi 사용 가능 (CUDA 드라이버 설치 시)
                proc = new ProcessBuilder("cmd.exe", "/c",
                        "nvidia-smi --query-gpu=index,utilization.gpu,memory.used --format=csv,noheader,nounits").start();
            } else {
                proc = new ProcessBuilder("bash", "-c",
                        "nvidia-smi --query-gpu=index,utilization.gpu,memory.used --format=csv,noheader,nounits").start();
            }

            BufferedReader reader = new BufferedReader(new InputStreamReader(proc.getInputStream()));
            String line;
            while ((line = reader.readLine()) != null) {
                String[] parts = line.trim().split(",");
                if (parts.length < 3) continue;
                float[] gpu = new float[3];
                gpu[0] = Float.parseFloat(parts[0].trim()); // index
                gpu[1] = Float.parseFloat(parts[1].trim()); // usage %
                gpu[2] = Float.parseFloat(parts[2].trim()); // mem(MB)
                list.add(gpu);
            }
        } catch (Exception e) {
            // GPU가 없거나 nvidia-smi 미설치
        }
        return list;
    }

}
