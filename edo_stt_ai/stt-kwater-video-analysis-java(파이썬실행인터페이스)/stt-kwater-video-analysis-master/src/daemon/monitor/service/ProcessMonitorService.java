package daemon.monitor.service;

import java.util.Arrays;
import java.util.List;

import daemon.com.properties.LoadProperties;
import daemon.com.sql.PrimarySessionFactory;
import daemon.com.util.SystemMonitorUtil;
import daemon.monitor.dao.ProcessMonitorDao;
import daemon.monitor.domain.ProcessMonitorVo;

public class ProcessMonitorService extends Thread {

	private ProcessMonitorDao processMonitorDao = null;
    private List<String> processNames;
    private int intervalSeconds;

    public ProcessMonitorService() {
        this.processMonitorDao = new ProcessMonitorDao(PrimarySessionFactory.getSqlSessionFactory());
        this.intervalSeconds = Integer.parseInt(LoadProperties.MONITOR_INTERVAL);
        this.processNames = Arrays.asList(
            LoadProperties.MONITOR_PROCESSES.split("\\s*,\\s*")
        );
    }

    @Override
    public void run() {
        System.out.println("ProcessMonitorService started. Interval = " + intervalSeconds + " sec");
        System.out.println("Target processes: " + String.join(", ", processNames));

        while (true) {
            try {
                runOnce();
                Thread.sleep(intervalSeconds * 1000L);
            } catch (Exception e) {
                e.printStackTrace();
            }
        }
    }

    private void runOnce() {
        try {
        	String gpuInfo = SystemMonitorUtil.getGpuUsageInfo();

        	for (String name : processNames) {
	            float cpu = SystemMonitorUtil.getProcessCpuUsage(name);
	            float mem = SystemMonitorUtil.getProcessMemoryUsageMb(name);
	            float disk = SystemMonitorUtil.getProcessDiskUsageMb(name);

                saveLog(name, cpu, mem, disk, gpuInfo);
            }

        } catch (Exception e) {
            e.printStackTrace();
        }
    }

    private void saveLog(String processName, float cpu, float mem, float disk, String gpuInfo) {
    	String userId = "monitor";

        ProcessMonitorVo vo = new ProcessMonitorVo();
        vo.setProcessName(processName);
        vo.setCpuUsage(cpu);
        vo.setMemoryUsageMb(mem);
        vo.setDiskUsageMb(disk);
        vo.setGpuUsageInfo(gpuInfo);
        vo.setFrstRgstrId(userId);
        vo.setLastUpdusrId(userId);
        processMonitorDao.insertMonitorLog(vo);

        System.out.printf("[Monitor] %15s CPU: %.1f%% | Mem: %.1fMB | GPU: %s%n",
        		processName, cpu, mem, gpuInfo);
    }

}
