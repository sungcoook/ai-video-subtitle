package daemon.result.service;

import java.util.List;

import daemon.com.properties.LoadProperties;
import daemon.com.sql.PrimarySessionFactory;
import daemon.com.util.DateUtil;
import daemon.request.dao.AnlsRequestDao;
import daemon.request.domain.AnlsVo;
import daemon.result.dao.SaveResultDao;

public class SaveResultService extends Thread {

    private AnlsRequestDao requestDao = null;
    private SaveResultDao resultDao = null;

    public SaveResultService() {
        requestDao = new AnlsRequestDao(PrimarySessionFactory.getSqlSessionFactory());
        resultDao = new SaveResultDao(PrimarySessionFactory.getSqlSessionFactory());
    }

    public void run() {
        Thread[] thread = null;

        int startInterval = Integer.parseInt(LoadProperties.START_INTERVAL);

        System.out.println("o Start SaveResultService, Delay " + startInterval + " seconds......");

        try {
            sleep(startInterval * 1000);
        } catch (InterruptedException ie) {
            ie.printStackTrace();
        }

        do {
            try {
                /*
                 * 영상분석이 완료된 과정 목록
                 * config.properties의 COUNT_ONCE 갯수만큼 한번에 조회
                 */
                List<AnlsVo> courseList = resultDao.findSaveCourseList(Integer.parseInt(LoadProperties.COUNT_ONCE));
                if (courseList != null) {
                    /*
                     * 영상분석결과 저장 Thread 생성
                     * config.properties의 REQUEST_THREAD_COUNT 갯수만큼 생성(COUNT_ONCE와 가급적 일치)
                     */
                    thread = new Thread[Integer.parseInt(LoadProperties.REQUEST_THREAD_COUNT)];

                    if (courseList.size() > 0) {
                        System.out.println(DateUtil.getDatetime() + " : # Read save course(count) : " + courseList.size());

                        AnlsVo courseVo = null;
                        for (int index = 0; index < courseList.size(); index++) {
                            courseVo = (AnlsVo)courseList.get(index);

                            boolean isRunThread = false;
                            do {
                                /*
                                 * 영상분석결과 저장 Thread에 과정정보(과정코드, 과정제목) 할당하여 분석 처리
                                 */
                                for (int i = 0; i < thread.length; i++) {
                                    if (thread[i] != null && !thread[i].isAlive()) {
                                        thread[i] = null;
                                    }

                                    if (thread[i] == null) {
                                        String name = "resultJob[" + courseVo.getSbjectId() + "]";
                                        System.out.println("Run " + name + " = " + courseVo.getSbjectNm());

                                        SaveResultJob resultJob = new SaveResultJob(name, courseVo, requestDao, resultDao);

                                        thread[i] = new Thread(resultJob);
                                        thread[i].start();

                                        isRunThread = true;
                                        break;
                                    }
                                }

                                sleep(500);
                            } while (!isRunThread);
                        }
                    }
                }

                /*
                 * 동작 중인 영상분석결과 저장 Thread가 종료될 때까지 대기
                 */
                for (int i = 0; i < thread.length; i++) {
                    if (thread[i] != null && thread[i].isAlive()) {
                        thread[i].join();
                    }
                }
            } catch (Exception e) {
                e.printStackTrace();
            }

            try {
                sleep(Integer.parseInt(LoadProperties.WAIT_INTERVAL) * 1000);
            } catch (InterruptedException ie) {
                ie.printStackTrace();
            }
        } while (true);
    }

    public void toPrint(String name, String msg) {
        System.out.println("\t" + name + " = " + msg);
    }

}