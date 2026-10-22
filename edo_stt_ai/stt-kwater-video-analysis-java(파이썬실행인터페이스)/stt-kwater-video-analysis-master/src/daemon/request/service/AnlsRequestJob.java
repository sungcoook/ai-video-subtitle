package daemon.request.service;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.List;

import org.apache.commons.exec.CommandLine;
import org.apache.commons.exec.DefaultExecutor;
import org.apache.commons.exec.ExecuteWatchdog;

import com.fasterxml.jackson.core.json.JsonReadFeature;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.cfg.CoercionAction;
import com.fasterxml.jackson.databind.cfg.CoercionInputShape;

import daemon.com.properties.LoadProperties;
import daemon.com.util.Code;
import daemon.com.util.DateUtil;
import daemon.com.util.FileUtil;
import daemon.request.dao.AnlsRequestDao;
import daemon.request.domain.AnlsLogVo;
import daemon.request.domain.AnlsVo;
import daemon.result.domain.CourseDto;

public class AnlsRequestJob  implements Runnable {

    private String name = null;
    private AnlsRequestDao requestDao = null;
    private AnlsVo anlsVo = null;

    private long GENERATE_TIME_OUT = Integer.parseInt(LoadProperties.GENERATE_TIME_OUT) * 1000;

    // 과정 전체 Runtime 합계
    private int TOTAL_RUNTIME = 0;

    public AnlsRequestJob(String name, AnlsVo anlsVo, AnlsRequestDao requestDao) {
        this.name = name;
        this.anlsVo = anlsVo;
        this.requestDao = requestDao;
    }

	public void run() {
        try {
            // 영상분석 상태(분석중) 변경
            anlsVo.setVidoAnalsStatCd(Code.ANALYZING);

            requestDao.updateCourseAnlsStts(anlsVo);
            toPrint("Analyzing [" + anlsVo.getSbjectNm() + "]");

            // 과정의 목차 목록(영상파일 경로 포함) 조회
            List<AnlsVo> videoList = requestDao.findAnlsVideoList(anlsVo);
            if (videoList != null && videoList.size() > 0) {
                StringBuilder sb = new StringBuilder();

                AnlsVo videoVo = null;
                for (int index = 0; index < videoList.size(); index++) {
                    videoVo = (AnlsVo)videoList.get(index);

                    int RUNTIME = videoVo.getScrinngTimeVu().intValue();
                    TOTAL_RUNTIME += RUNTIME;

                    if (videoVo.getVidoFlpth() != null) {
                        if (!videoVo.getVidoFlpth().endsWith(File.separator)) {
                            videoVo.setVidoFlpth(videoVo.getVidoFlpth() + File.separator);
                        }
                    }

                    // 영상파일경로 유효여부 확인
                    File file = new File(videoVo.getVidoFlpth() + videoVo.getVidoFileNm());
                    if (file.exists()) {
                        /*
                         * 영상분석 -i 옵션 값 생성
                         * 포맷 : 영상파일경로1|목차코드1|목차제목1,영상파일경로2|목차코드2|목차제목2, ...
                         */
                        sb.append(videoVo.getVidoFlpth());
                        sb.append(videoVo.getVidoFileNm());
                        sb.append("|");
                        sb.append(videoVo.getCntntsId());
                        sb.append("|");
                        sb.append(videoVo.getCntntsNm().replaceAll("[^가-힣a-zA-Z0-9-/]", ""));

                        toPrint(videoVo.getCntntsNm() + "(" + videoVo.getVidoFlpth() + videoVo.getVidoFileNm() + ")");

                        toPrint("Runtime : " + RUNTIME);
                    } else {
                    	String errMsg = "File not found : " + videoVo.getVidoFlpth() + videoVo.getVidoFileNm();
                        toPrint(errMsg);

                        processAnlsFail(errMsg);
                        return;
                    }
                }

                toPrint("Total runtime : " + TOTAL_RUNTIME);

                // 영상정보 파라미터 생성
                String paramInput = sb.toString();

                // 영상분석 상태
                boolean status = false;

                try {
                	status = generateSummary(paramInput);
                } catch (Exception e) {
                    try {
                        processReanalzing();
                    } catch (Exception se) {
                        se.printStackTrace();
                    }

                    e.printStackTrace();
                    return;
                }

                if (status) {
                    // 영상분석 상태(완료) 변경
                    AnlsVo courseVo = new AnlsVo();
                    courseVo.setVidoAnalsSeq(anlsVo.getVidoAnalsSeq());
                    courseVo.setSbjectId(anlsVo.getSbjectId());
                    courseVo.setCntntsJsonCtnt(anlsVo.getCntntsJsonCtnt());
                    courseVo.setVidoAnalsStatCd(Code.ANLS_COMPLETE);

                    requestDao.updateCourseAnlsStts(courseVo);

                    toPrint("Analysis completed.");
                } else {
                	String errMsg = "Analysis failed : " + anlsVo.getSbjectNm() + "(" + anlsVo.getSbjectId() + ")";
                    toPrint(errMsg);

                    processAnlsFail(errMsg);
                    return;
                }
            } else {
                // 영상분석 실패(목차 목록 미존재)
            	String errMsg = "Analysis failed(no vidoeList) : " + anlsVo.getSbjectNm() + "(" + anlsVo.getSbjectId() + ")";
                toPrint(errMsg);

                processAnlsFail(errMsg);
                return;
            }
        } catch (Exception e) {
            try {
            	String errMsg = e.toString().substring(0, 400) + " : " + anlsVo.getSbjectNm() + "(" + anlsVo.getSbjectId() + ")";
                processAnlsFail(errMsg);
            } catch (Exception se) {
                se.printStackTrace();
            }

            e.printStackTrace();
        }
    }

    /*
     * 영상분석 실패 상태 변경
     */
    public void processAnlsFail(String errMsg) throws Exception {
        AnlsVo courseVo = new AnlsVo();
        courseVo.setVidoAnalsSeq(anlsVo.getVidoAnalsSeq());
        courseVo.setSbjectId(anlsVo.getSbjectId());
        courseVo.setVidoAnalsStatCd(Code.ANLS_FAIL);
        courseVo.setVidoAnalsErrCtnt(errMsg);

        requestDao.updateCourseAnlsStts(courseVo);

        deleteResultFile();
    }

    /*
     * 수동 영상분석 상태 변경
     */
    public void processAnlsManual() throws Exception {
        AnlsVo courseVo = new AnlsVo();
        courseVo.setVidoAnalsSeq(anlsVo.getVidoAnalsSeq());
        courseVo.setSbjectId(anlsVo.getSbjectId());
        courseVo.setVidoAnalsStatCd(Code.ANLS_FAIL);

        requestDao.updateCourseAnlsStts(courseVo);

        deleteResultFile();
    }

    public void processReanalzing() throws Exception {
        AnlsVo courseVo = new AnlsVo();
        courseVo.setVidoAnalsSeq(anlsVo.getVidoAnalsSeq());
        courseVo.setSbjectId(anlsVo.getSbjectId());

        // 변환 실패시 5번까지 재시도
        int count = requestDao.findCourseNmtm(courseVo);
        if (count >= 5) {
            courseVo.setVidoAnalsStatCd(Code.ANLS_FAIL);
        } else {
            // 영상시간이 10시간이 넘는 경우 수동 변환 실시
            if (TOTAL_RUNTIME >= 3600 * 10) {
                courseVo.setVidoAnalsStatCd(Code.ANLS_FAIL);
            } else {
                courseVo.setVidoAnalsStatCd(Code.REANALYSIS);
            }
        }

        requestDao.updateCourseAnlsStts(courseVo);

        deleteResultFile();
    }

    /*
     * 영상분석 참조 파일 전체 삭제
     */
    public void deleteResultFile() throws Exception {
        String sttResultPath = "";
        if (!LoadProperties.STT_RESULT_PATH.endsWith(File.separator)) {
            sttResultPath = LoadProperties.STT_RESULT_PATH + File.separator;
        }

        StringBuilder sb = new StringBuilder();
        sb.append(sttResultPath).append(anlsVo.getSbjectId()).append(File.separator);
        sb.append(anlsVo.getCntntsId()).append(File.separator);

        String resultDir = sb.toString();
        File resultFile = new File(resultDir);
        if (resultFile.exists()) {
            FileUtil.deleteDirsAndFiles(resultFile);
        }
    }

    /*
     * 영상분석 처리
     */
    public boolean generateSummary(String paramInput) throws Exception {
        StringBuilder sb = new StringBuilder();

        // 영상분석 명령어 경로 끝의 디렉토리 구분자 확인(추가)
        String sttRootPath = "";
        if (!LoadProperties.STT_ROOT_PATH.endsWith(File.separator)) {
            sttRootPath = LoadProperties.STT_ROOT_PATH + File.separator;
        }

        // 영상분석 결과 경로 끝의 디렉토리 구분자 확인(추가)
        String sttResultPath = "";
        if (!LoadProperties.STT_RESULT_PATH.endsWith(File.separator)) {
            sttResultPath = LoadProperties.STT_RESULT_PATH + File.separator;
        }

        /*
         *  영상분석 명령어 경로 설정
         * -i(--input)        : required=True, Input video path and name
         * -o(--output)       : Output folder path
         * -k(--api_key)      : insert API Key
         * -n(--name)         : default="", result text file name
         * -l                 : LANGGRAPH 생성 결과 검증 여부 (0: 미검증, 1: 검증)
         * -w                 : WHISPER 종류 (0: triton, 1: openai)
         * -g                 : LLM 종류 (0: vllm, 1: gpt)
         * -c                 : 스크립트 교정 여부 (0: 미교정, 1: 교정)
         * -f                 : wav와 srt 덮어쓰기 여부 (0: 스킵, 1: 덮어쓰기)
         * -p 1 1 1 1 1       : STT 기능 분할  1.자막 추출  2.오탈자 교정  3.타임라인 요약  4.전체요약  5.영문번역
         * -a "js105.json"    : 일부 작업만 호출할 경우 기존에 생성된 json 파일사용
         */
        sb.append(sttRootPath).append(LoadProperties.STT_CMD).append(" ");
        sb.append("-i ").append("\"").append(paramInput).append("\" ");
        sb.append("-o ").append("\"").append(sttResultPath).append(anlsVo.getSbjectId()).append(File.separator).append(anlsVo.getCntntsId()).append("\" ");
        sb.append("-k ").append("\"").append(LoadProperties.STT_KEY).append("\" ");
        sb.append("-l ").append(LoadProperties.STT_LANGGRAPH).append(" ");
        sb.append("-w ").append(LoadProperties.STT_WHISPER).append(" ");
        sb.append("-g ").append(LoadProperties.STT_LLM).append(" ");
        sb.append("-c ").append(LoadProperties.STT_CORRECTION).append(" ");
        sb.append("-f ").append(LoadProperties.STT_FORCE_AUDIO).append(" ");
        sb.append("-n ").append("\"").append(anlsVo.getMediaId()).append("\" ");

        // 분석 요청 종류에 따른 옵션 생성
        String defaultOption = "-p 1 1 1 1 1 ";
        if (Code.REQ_SUMMARY.equals(anlsVo.getVidoAnalsKndCd())) {
            makeModifiedJson(anlsVo, requestDao, sttResultPath, sb, "-p 0 0 1 1 0 ", defaultOption);
        } else if (Code.REQ_TRANSLATE.equals(anlsVo.getVidoAnalsKndCd())) {
            makeModifiedJson(anlsVo, requestDao, sttResultPath, sb, "-p 0 0 1 1 1 ", defaultOption);
        }
        else {
        	// 영문 번역은 수행 안함
        	sb.append(defaultOption);
        }

        // (source .venv/bin/activate; python main.py -i "${FLV_HOME}/rs109.mp4|9|rs109" -o "${RESULT_HOME}/9" -n 109 -k "empty" -l 0 -w 0 -g 0 -p 1 1 1 1 0 )
        String command = sb.toString();
        toPrint("Command : " + command);

        File workDir = new File(sttRootPath);
        String pythonPath;
        if (System.getProperty("os.name").toLowerCase().contains("win")) {
            // 윈도우: .venv\Scripts\python.exe
            pythonPath = sttRootPath + ".venv\\Scripts\\python.exe";
        } else {
            // 리눅스/유닉스: .venv/bin/python
            pythonPath = sttRootPath + ".venv/bin/python";
        }

        String commandWithVenv = pythonPath + " " + command;
        toPrint("CommandWithVenv : " + commandWithVenv);

        // 영상분석 명령어 실행
        CommandLine cmdLine = CommandLine.parse(commandWithVenv);

        ExecuteWatchdog watchdog = new ExecuteWatchdog(GENERATE_TIME_OUT);

        DefaultExecutor exe = new DefaultExecutor();
        exe.setWorkingDirectory(workDir);
        exe.setWatchdog(watchdog);
        exe.execute(cmdLine);

        // 영상분석 결과 JSON 파일 생성 여부 확인
        sb = new StringBuilder();
        sb.append(sttResultPath).append(anlsVo.getSbjectId()).append(File.separator);
        sb.append(anlsVo.getCntntsId()).append(File.separator);
        sb.append(anlsVo.getMediaId()).append(".json");

        String jsonFile = sb.toString();
        toPrint(DateUtil.getDatetime() + " : [" + anlsVo.getSbjectNm() + "] JSON file : " + jsonFile);

        // 영상분석 결과 JSON 파일 유무에 따라 true/false 리턴
        File file = new File(jsonFile);
        if (file.exists()) {
        	// 결과 JSON 파일 저장
        	String json = new String(Files.readAllBytes(file.toPath()), StandardCharsets.UTF_8);
        	// System.out.println(json);
        	anlsVo.setCntntsJsonCtnt(json);
            return true;
        } else {
            return false;
        }
    }

    /**
     * 영상분석 로그 출력 및 DB 저장
     */
	private void makeModifiedJson(AnlsVo anlsVo, AnlsRequestDao requestDao, String sttResultPath, StringBuilder sb,
			String pValue, String defaultOption) {

		AnlsVo lastSuccessAnlsVo = null;
		try {
		    lastSuccessAnlsVo = requestDao.findLastSuccessAnls(anlsVo);
		} catch (Exception e) {
		    toPrint("Error getting successful analysis result : " + anlsVo.getCntntsNm());
		    sb.append(defaultOption);
		    return;
		}

		if (lastSuccessAnlsVo == null) {
		    toPrint("No successful analysis result : " + anlsVo.getCntntsNm());
		    sb.append(defaultOption);
		    return;
		}

		String modifiedJson = sttResultPath + anlsVo.getSbjectId() + File.separator + anlsVo.getCntntsId() + "_" + anlsVo.getVidoAnalsKndCd() + ".json";
		String lastSuccessJson = lastSuccessAnlsVo.getCntntsJsonCtnt().replace("\\n", "\n").replace("\uFEFF", "");
		String koSubttl = null;
		try {
			koSubttl = requestDao.findVdoAnlsTreeKoSbttl(anlsVo).replace("\\n", "\n").replace("\uFEFF", "");
		} catch (Exception e) {
			toPrint("Error getting koSubttl for " + anlsVo.getVidoAnalsKndCd() + ": " + anlsVo.getCntntsNm());
			sb.append(defaultOption);
			return;
		}

		try {
			ObjectMapper objectMapper = new ObjectMapper();
			objectMapper.configure(JsonReadFeature.ALLOW_UNESCAPED_CONTROL_CHARS.mappedFeature(), true);
			objectMapper.coercionConfigFor(ArrayList.class).setCoercion(CoercionInputShape.EmptyString,
					CoercionAction.AsNull);

			CourseDto courseDto = objectMapper.readValue(
				lastSuccessJson,
				new TypeReference<CourseDto>() {}
			);

			if (koSubttl != null && koSubttl.length() > 0) {
				toPrint("ChangeKoSubttl : " + koSubttl.substring(0, Math.min(200, koSubttl.length())));
				courseDto.getLocal().get(0).setTimestamp_script(koSubttl);
				courseDto.getLocal().get(0).setTimestamp_script_correction(koSubttl);
			} else {
				toPrint("No koSubttl for " + anlsVo.getVidoAnalsKndCd() + ": " + anlsVo.getCntntsNm());
				sb.append(defaultOption);
				return;
			}

			File file = new File(modifiedJson);
			File parentDir = file.getParentFile();
			if (!parentDir.exists()) parentDir.mkdirs();
			objectMapper.writerWithDefaultPrettyPrinter().writeValue(file, courseDto);

			sb.append(pValue);
			sb.append("-a ").append(modifiedJson).append(" ");
		} catch (Exception e) {
			toPrint("Error making koSubttl JSON for " + anlsVo.getVidoAnalsKndCd() + ": " + anlsVo.getCntntsNm());
			sb.append(defaultOption);
		}

	}

    /**
     * 영상분석 로그 출력 및 DB 저장
     */
    public void toPrint(String msg) {
        System.out.println("\t" + name + " = " + msg);

        try {
            AnlsLogVo anlsLogVo = new AnlsLogVo();
            anlsLogVo.setVidoAnalsSeq(anlsVo.getVidoAnalsSeq());
            anlsLogVo.setVidoAnalsLogId(name);
            anlsLogVo.setLogCtnt(msg);

            anlsLogVo.setFrstRgstrId(anlsVo.getFrstRgstrId());
            anlsLogVo.setLastUpdusrId(anlsVo.getLastUpdusrId());

            requestDao.insertVideoAnlsLog(anlsLogVo);
        } catch (Exception e) {
            e.printStackTrace();
        }
    }

}