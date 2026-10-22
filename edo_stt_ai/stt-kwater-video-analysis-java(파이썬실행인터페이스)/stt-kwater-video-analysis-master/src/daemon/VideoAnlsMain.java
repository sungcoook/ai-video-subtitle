package daemon;

import daemon.com.properties.LoadProperties;
import daemon.request.service.AnlsRequestService;
import daemon.result.service.SaveResultService;
import daemon.monitor.service.ProcessMonitorService;

public class VideoAnlsMain {

	public static void main(String[] args) {
		System.out.println("------------------------------------------------------------");
		System.out.println("    VideoAnlsMain start !");
		System.out.println("------------------------------------------------------------");

		try {
			LoadProperties.init();
		} catch (Exception e) {
			e.printStackTrace();

			System.out.println("------------------------------------------------------------");
			System.out.println("  VideoAnlsMain finished.");
			System.out.println("============================================================");

			System.exit(1);
		}

		try {
			AnlsRequestService analysisService = new AnlsRequestService();
			analysisService.start();

			SaveResultService resultService = new SaveResultService();
			resultService.start();

		    ProcessMonitorService monitorService = new ProcessMonitorService();
		    monitorService.start();
		} catch (Exception ex) {
			ex.printStackTrace();
		}
	}

}
