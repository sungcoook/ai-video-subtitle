package daemon.request.service;

import java.util.ArrayList;
import java.util.List;

import daemon.com.properties.LoadProperties;
import daemon.com.sql.PrimarySessionFactory;
import daemon.com.util.DateUtil;
import daemon.request.dao.AnlsRequestDao;
import daemon.request.domain.AnlsVo;

public class AnlsRequestService extends Thread {

    private AnlsRequestDao requestDao = null;

    public AnlsRequestService() {
        requestDao = new AnlsRequestDao(PrimarySessionFactory.getSqlSessionFactory());
    }

    public void run() {
        int startInterval = Integer.parseInt(LoadProperties.START_INTERVAL);

        System.out.println("o Start AnlsRequestService, Delay " + startInterval + " seconds......");

        try {
            sleep(startInterval * 1000);
        } catch (InterruptedException ie) {
            ie.printStackTrace();
        }

        do {
            try {
                /*
                 * 영상분석 Thread 생성
                 * config.properties의 REQUEST_THREAD_COUNT 갯수만큼 생성(COUNT_ONCE와 가급적 일치)
                 */
                Thread[] thread = null;

                /*
                 * 과정 목록
                 * config.properties의 COUNT_ONCE 갯수만큼 한번에 조회
                 */

                List<AnlsVo> courseList = requestDao.findAnlsCourseList(Integer.parseInt(LoadProperties.COUNT_ONCE));
                if (courseList != null && courseList.size() > 0) {
                    System.out.println(DateUtil.getDatetime() + " : # Read course(count) : " + courseList.size());

                    List<AnlsVo> anlsList = new ArrayList<AnlsVo>();
                    AnlsVo courseVo = null;
                    for (int index = 0; index < courseList.size(); index++) {
                        courseVo = (AnlsVo)courseList.get(index);

                        /*
                         * 1시간 이상인 경우 1개의 과정만 변환 처리하도록 처리
                         */
                        int runtime = requestDao.findCourseRuntime(courseVo);
                        if (runtime <= 3600) {
                            // 1시간 이하 영상은 Thread 개수만큼 동시 변환 처리
                            anlsList.add(courseVo);

                            if (anlsList.size() == Integer.parseInt(LoadProperties.REQUEST_THREAD_COUNT)) {
                                break;
                            }
                        } else {
                            // 1시간 초과 영상은 1개만 변환 처리
                            if (anlsList.size() == 0) {
                                anlsList.add(courseVo);
                            }
                            break;
                        }
                    }

                    System.out.println(DateUtil.getDatetime() + " : # Analysis course(count) : " + anlsList.size());

                    // 변환 과정 수만큼 Thread 생성
                    thread = new Thread[anlsList.size()];

                    for (int index = 0; index < anlsList.size(); index++) {
                        courseVo = (AnlsVo)anlsList.get(index);

                        boolean isRunThread = false;
                        do {
                            /*
                             * 영상분석 Thread에 과정정보(과정코드, 과정제목) 할당하여 분석 처리
                             */
                            for (int i = 0; i < thread.length; i++) {
                                // 동작중이지 않은 Thread 초기화
                                if (thread[i] != null && !thread[i].isAlive()) {
                                    thread[i] = null;
                                }

                                // 초기화 된 Thread에 작업 부여
                                if (thread[i] == null) {
                                    String name = "requestJob[" + courseVo.getSbjectId() + "]";
                                    System.out.println("Run " + name + " = " + courseVo.getSbjectNm());

                                    AnlsRequestJob requestJob = new AnlsRequestJob(name, courseVo, requestDao);

                                    thread[i] = new Thread(requestJob);
                                    thread[i].start();

                                    isRunThread = true;
                                    break;
                                }
                            }

                            sleep(500);
                        } while (!isRunThread);
                    }
                }

                /*
                 * 동작 중인 영상분석 Thread가 종료될 때까지 대기
                 */
                if (thread != null) {
                    for (int i = 0; i < thread.length; i++) {
                        if (thread[i] != null && thread[i].isAlive()) {
                            thread[i].join();
                        }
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