package daemon.monitor.domain;

import daemon.com.dao.BaseVo;
import lombok.Getter;
import lombok.Setter;
import lombok.ToString;

@Getter
@Setter
@ToString

public class ProcessMonitorVo extends BaseVo {

	// 프로세스명
    private String processName;

    // CPU 사용량
    private float cpuUsage;

    // 메모리 사용량
    private float memoryUsageMb;

    // 디스크 사용량
    private float diskUsageMb;

    // GPU 사용률과 메모리 사용률
    private String gpuUsageInfo;

}