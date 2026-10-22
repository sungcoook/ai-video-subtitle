package daemon.result.service;

import java.io.File;
import java.util.ArrayList;
import java.util.List;
import java.util.stream.Collectors;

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
import daemon.com.util.FileUtil;
import daemon.request.dao.AnlsRequestDao;
import daemon.request.domain.AnlsLogVo;
import daemon.request.domain.AnlsVo;
import daemon.result.dao.SaveResultDao;
import daemon.result.domain.CourseConVo;
import daemon.result.domain.CourseDto;
import daemon.result.domain.CourseTagVo;
import daemon.result.domain.VideoConVo;
import daemon.result.domain.VideoContentDto;
import daemon.result.domain.VideoDto;
import daemon.result.domain.VideoTagVo;
import daemon.result.domain.VideoTimelineDto;
import daemon.result.domain.VideoTimelineImgVo;
import daemon.result.domain.VideoTimelineVo;

public class SaveResultJob  implements Runnable {

    private String name = null;
    private AnlsRequestDao requestDao = null;
    private SaveResultDao resultDao = null;
    private AnlsVo anlsVo = null;

    private long GENERATE_TIME_OUT = 600 * 1000;
    private long MAX_RECONVERSION_ATTEMPTS = Integer.parseInt(LoadProperties.MAX_RECONVERSION_ATTEMPTS);

    public SaveResultJob(String name, AnlsVo anlsVo, AnlsRequestDao requestDao, SaveResultDao resultDao) {
        this.name = name;
        this.anlsVo = anlsVo;
        this.requestDao = requestDao;
        this.resultDao = resultDao;
    }

    public void run() {
        try {
            // 영상분석 결과 상태(저장중) 변경
            anlsVo.setVidoAnalsStatCd(Code.SAVE_ING);

            requestDao.updateCourseAnlsStts(anlsVo);
            toPrint("Saving.");

            // 영상분석결과 경로 끝의 디렉토리 구분자 확인(추가)
            String sttResultPath = "";
            if (!LoadProperties.STT_RESULT_PATH.endsWith(File.separator)) {
                sttResultPath = LoadProperties.STT_RESULT_PATH + File.separator;
            }

            StringBuilder sb = new StringBuilder();
            sb.append(sttResultPath).append(anlsVo.getSbjectId()).append(File.separator);
            sb.append(anlsVo.getCntntsId()).append(File.separator);
            sb.append(anlsVo.getMediaId()).append(".json");

            String jsonFile = sb.toString();
            toPrint("JSON file : " + jsonFile);

            File file = new File(jsonFile);
            if (file.exists()) {
                CourseDto courseDto = null;

                try {
                    ObjectMapper objectMapper = new ObjectMapper();
                    objectMapper.configure(JsonReadFeature.ALLOW_UNESCAPED_CONTROL_CHARS.mappedFeature(), true);
                    objectMapper.coercionConfigFor(ArrayList.class)
                        .setCoercion(CoercionInputShape.EmptyString, CoercionAction.AsNull);
                    courseDto = objectMapper.readValue(file, new TypeReference<CourseDto>() {
                    });
                } catch (Exception e) {
                    try {
                        processReanalzing();
                    } catch (Exception se) {
                        se.printStackTrace();
                    }

                    e.printStackTrace();
                    return;
                }

                if (courseDto != null) {
                    initSaveInfo();
                    toPrint("Previous infomation is initialized.");

                    // 과정정보 저장
                    saveCourseInfo(courseDto);
                    toPrint("Course infomation is saved.");

                    List<VideoDto> videoList = courseDto.getLocal();
                    if (videoList != null && videoList.size() > 0) {
                        // 목차정보 저장
                        boolean isValid = saveVideoInfo(videoList, courseDto);
                        if (isValid) {
                            toPrint("Video infomation is saved.");

                            // 미리보기 생성
                            AnlsVo courseVo = new AnlsVo();
                            courseVo.setSbjectId(anlsVo.getSbjectId());
                            courseVo.setCntntsId(anlsVo.getCntntsId());

                            List<AnlsVo> saveVideoList = resultDao.findSaveVideoList(courseVo);
                            if (videoList != null && videoList.size() > 0) {
                                // 미리보기, 썸네일 기존 디렉토리 초기화(삭제)
                                deletePreviewFile();
                                toPrint("Remove preview video, thumnail images.");

                                List<VideoTimelineVo> saveTimelineList = null;
                                for (AnlsVo videoVo : saveVideoList) {
                                    // 미리보기 영상 생성
                                    savePreview(videoVo);

                                    // 썸네일 생성
                                    saveTimelineList = resultDao.findSaveTimelineList(videoVo);
                                    if (saveTimelineList != null && saveTimelineList.size() > 0) {
                                        for (VideoTimelineVo timelineVo : saveTimelineList) {
                                            saveTimelineImage(videoVo, timelineVo);
                                        }
                                    } else {
                                    	String errMsg = "Timeline is not exists.";
                                        toPrint(errMsg);

                                        processSaveFail(errMsg);
                                        return;
                                    }
                                }

                                processSaveSuccess();
                            } else {
                            	String errMsg = "VideoList is not exists.";
                                toPrint(errMsg);

                                processSaveFail(errMsg);
                                return;
                            }
                        } else {
                        	String errMsg = "Video timeline is not valid. Analysis again.";
                            toPrint(errMsg);

                            processReanalzing();
                        }
                    } else {
                    	String errMsg = "Parsing result(video infomation) error : " + jsonFile;
                        toPrint(errMsg);

                        processSaveFail(errMsg);
                        return;
                    }
                } else {
                	String errMsg = "Parsing result(course infomation) error : " + jsonFile;
                    toPrint(errMsg);

                    processSaveFail(errMsg);
                    return;
                }
            } else {
                toPrint("Parsing result file not found : " + jsonFile);

                processReanalzing();
                return;
            }
        } catch (Exception e) {
            try {
            	String fullErrorString = e.toString();
            	String errMsg = fullErrorString.substring(0, Math.min(fullErrorString.length(), 400)) + " : " + anlsVo.getSbjectNm() + "(" + anlsVo.getSbjectId() + ")";
                processSaveFail(errMsg);
            } catch (Exception se) {
                se.printStackTrace();
            }

            e.printStackTrace();
        }
    }

    public void processSaveSuccess() throws Exception {
        AnlsVo videoVo = new AnlsVo();
        videoVo.setVidoAnalsSeq(anlsVo.getVidoAnalsSeq());
        videoVo.setSbjectId(anlsVo.getSbjectId());
        videoVo.setVidoAnalsStatCd(Code.SAVE_COMPLETE);

        requestDao.updateCourseAnlsStts(videoVo);

        deleteDirsAndFilesOnlyWav();
    }

    public void processSaveFail(String errMsg) throws Exception {
        AnlsVo courseVo = new AnlsVo();
        courseVo.setVidoAnalsSeq(anlsVo.getVidoAnalsSeq());
        courseVo.setSbjectId(anlsVo.getSbjectId());
        courseVo.setVidoAnalsStatCd(Code.SAVE_FAIL);
        courseVo.setVidoAnalsErrCtnt(errMsg);

        requestDao.updateCourseAnlsStts(courseVo);

        initSaveInfo();

        deleteResultFile();
    }

    public void processReanalzing() throws Exception {
        AnlsVo courseVo = new AnlsVo();
        courseVo.setVidoAnalsSeq(anlsVo.getVidoAnalsSeq());
        courseVo.setSbjectId(anlsVo.getSbjectId());

        int count = requestDao.findCourseNmtm(courseVo);
        if (count >= 5) {
            courseVo.setVidoAnalsStatCd(Code.ANLS_FAIL);
            courseVo.setVidoAnalsErrCtnt("분석횟수 " + count + " 초과하여 실패.");
        } else {
            courseVo.setVidoAnalsStatCd(Code.REANALYSIS);
        }

        requestDao.updateCourseAnlsStts(courseVo);

        deleteDirsAndFilesOnlyWav();
    }

    public void initSaveInfo() throws Exception {
        AnlsVo courseVo = new AnlsVo();
        courseVo.setCntntsId(anlsVo.getCntntsId());
        courseVo.setSbjectId(anlsVo.getSbjectId());

        resultDao.deleteCourseHashTag(courseVo);
        resultDao.deleteCourseContent(courseVo);
        resultDao.deleteVideoHashTag(courseVo);
        resultDao.deleteVideoTmln(courseVo);
        resultDao.deleteVideoTmlnImg(courseVo);
        resultDao.deleteVideoContent(courseVo);
    }

    public void deleteDirsAndFilesOnlyWav() throws Exception {
        String sttResultPath = "";
        if (!LoadProperties.STT_RESULT_PATH.endsWith(File.separator)) {
            sttResultPath = LoadProperties.STT_RESULT_PATH + File.separator;
        }

        StringBuilder sb = new StringBuilder();
        sb.append(sttResultPath).append(anlsVo.getSbjectId()).append(File.separator);
        sb.append(anlsVo.getCntntsId());

        String resultDir = sb.toString();
        File resultFile = new File(resultDir);
        if (resultFile.exists()) {
            FileUtil.deleteDirsAndFilesOnlyWav(resultFile);
        }
    }

    public void deleteResultFile() throws Exception {
        String sttResultPath = "";
        if (!LoadProperties.STT_RESULT_PATH.endsWith(File.separator)) {
            sttResultPath = LoadProperties.STT_RESULT_PATH + File.separator;
        }

        StringBuilder sb = new StringBuilder();
        sb.append(sttResultPath).append(anlsVo.getSbjectId()).append(File.separator);
        sb.append(anlsVo.getCntntsId());

        String resultDir = sb.toString();
        File resultFile = new File(resultDir);
        if (resultFile.exists()) {
            //FileUtil.deleteDirsAndFiles(resultFile);
            FileUtil.deleteDirsAndFilesOnlyWav(resultFile);
        }
    }

    public void deletePreviewFile() throws Exception {
        String webRootPath = "";
        if (!LoadProperties.WEB_ROOT_PATH.endsWith(File.separator)) {
            webRootPath = LoadProperties.WEB_ROOT_PATH + File.separator;
        }

        StringBuilder sb = new StringBuilder();
        sb.append(webRootPath).append(anlsVo.getSbjectId()).append(File.separator);
        sb.append(anlsVo.getCntntsId()).append(File.separator);

        String resultDir = sb.toString();
        File resultFile = new File(resultDir);
        if (resultFile.exists()) {
            FileUtil.deleteDirsAndFiles(resultFile);
        }
    }

    public void saveCourseInfo(CourseDto courseDto) throws Exception {
        CourseConVo courseConVo = new CourseConVo();
        courseConVo.setSbjectId(anlsVo.getSbjectId());
        courseConVo.setFrstRgstrId(anlsVo.getFrstRgstrId());
        courseConVo.setLastUpdusrId(anlsVo.getLastUpdusrId());

        // 오디오 트랙이 없거나 소리를 변환할 수 없을 경우, 에러 메시지를 저장
        if (courseDto.getError_message().length() > 0) {
        	courseConVo.setSbjectSmyCtnt(courseDto.getError_message());
        } else {
        	courseConVo.setSbjectSmyCtnt(courseDto.getSummary_all_text());
        }

        resultDao.insertCourseContent(courseConVo);

        if(courseDto.getTag_all_text() != null) {
	        // 해시태그 List 중복 제거
	        List<String> crseTagList = courseDto.getTag_all_text().stream().distinct().collect(Collectors.toList());
	        if (crseTagList != null) {
	            CourseTagVo courseTagVo = null;
	            for (String crseTag : crseTagList) {
	                courseTagVo = new CourseTagVo();
	                courseTagVo.setSbjectId(anlsVo.getSbjectId());
	                courseTagVo.setKwrdTagNm(crseTag.replaceAll("[^가-힣a-zA-Z-]", ""));
	                courseTagVo.setFrstRgstrId(anlsVo.getFrstRgstrId());
	                courseTagVo.setLastUpdusrId(anlsVo.getLastUpdusrId());

	                if (resultDao.countCourseTag(courseTagVo) == 0) {
	                    resultDao.insertCourseTag(courseTagVo);
	                }
	            }
	        }
        }
    }

    public boolean saveVideoInfo(List<VideoDto> videoList, CourseDto courseDto) throws Exception {
        VideoConVo videoConVo = null;
        VideoTagVo videoTagVo = null;
        VideoTimelineDto videoTimeline = null;
        VideoTimelineVo videoTimelineVo = null;
        for (VideoDto videoDto : videoList) {
            videoConVo = new VideoConVo();
            videoConVo.setCntntsId(anlsVo.getCntntsId());
            videoConVo.setSbjectId(anlsVo.getSbjectId());
            videoConVo.setFrstRgstrId(anlsVo.getFrstRgstrId());
            videoConVo.setLastUpdusrId(anlsVo.getLastUpdusrId());

            // 오디오 트랙이 없거나 소리를 변환할 수 없을 경우, 에러 메시지를 저장
            if (courseDto.getError_message().length() > 0) {
            	videoConVo.setCntntsKoreanScriptCtnt(courseDto.getError_message());
            	videoConVo.setCntntsKoreanSmyCtnt(courseDto.getError_message());
            	videoConVo.setCntntsKoreanCaptCtnt(courseDto.getError_message());
            	videoConVo.setCntntsEnglCaptCtnt(courseDto.getError_message());
            	videoConVo.setCntntsEnglSmyCtnt(courseDto.getError_message());
            	videoConVo.setCntntsEnglScriptCtnt(courseDto.getError_message());
            } else {
            	videoConVo.setCntntsKoreanScriptCtnt(videoDto.getFull_script());
            	videoConVo.setCntntsKoreanScriptCrrcCtnt(videoDto.getFull_script_correction());
            	videoConVo.setCntntsKoreanSmyCtnt(videoDto.getSummary());
            	videoConVo.setCntntsKoreanCaptCtnt(videoDto.getTimestamp_script());
            	videoConVo.setCntntsKoreanCaptCrrcCtnt(videoDto.getTimestamp_script_correction());
            	videoConVo.setCntntsEnglCaptCtnt(videoDto.getKo2en_timestamp_script());
            	videoConVo.setCntntsEnglSmyCtnt(videoDto.getKo2en_summary());
            	videoConVo.setCntntsEnglScriptCtnt(videoDto.getKo2en_full_script());

            	videoConVo.setLrnGoalKoreanNm(videoDto.getLearning_goal());
            	videoConVo.setLrnGoalKoreanCtnt(joinListWithNewline(videoDto.getLearning_contents()));
            	videoConVo.setLrnGoalEnglNm(videoDto.getKo2en_learning_goal());
            	videoConVo.setLrnGoalEnglCtnt(joinListWithNewline(videoDto.getKo2en_learning_contents()));
            }

            // 사용하지 않는 데이터
            List<VideoContentDto> videoContentList = videoDto.getContents_text();

            resultDao.insertVideoContent(videoConVo);

            if (videoDto.getTag_text() != null) {
	            // 해시태그 List 중복 제거
	            List<String> videoTagList = videoDto.getTag_text().stream().distinct().collect(Collectors.toList());
	            List<String> videoTagEnglList = new ArrayList<>();
	            if (videoDto.getKo2en_tag_text() != null) {
	                videoTagEnglList = videoDto.getKo2en_tag_text().stream().distinct().collect(Collectors.toList());
	            }

	            for (int i = 0; i < videoTagList.size(); i++) {
	                videoTagVo = new VideoTagVo();
	                videoTagVo.setCntntsId(anlsVo.getCntntsId());
	                videoTagVo.setSbjectId(anlsVo.getSbjectId());
	                videoTagVo.setFrstRgstrId(anlsVo.getFrstRgstrId());
	                videoTagVo.setLastUpdusrId(anlsVo.getLastUpdusrId());
	                videoTagVo.setKwrdTagNm(videoTagList.get(i).replaceAll("[^가-힣a-zA-Z-]", ""));
	                if (videoTagEnglList != null && i < videoTagEnglList.size()) {
	                    String tagEngl = videoTagEnglList.get(i);
	                    if (tagEngl != null) {
	                        videoTagVo.setKwrdEnglTagNm(tagEngl);
	                    }
	                }

	                if (resultDao.countVideoTag(videoTagVo) == 0) {
	                    resultDao.insertVideoTag(videoTagVo);
	                }
	            }
            }

            int lastTmlnEnd = 0;
            List<VideoTimelineDto> videoTimeList = videoDto.getTimeline_text();
            if (videoTimeList != null) {
	            for (int index = 0; index < videoTimeList.size(); index++) {
	                videoTimeline = videoTimeList.get(index);

	                videoTimelineVo = new VideoTimelineVo();
	                videoTimelineVo.setCntntsId(anlsVo.getCntntsId());
	                videoTimelineVo.setSbjectId(anlsVo.getSbjectId());
	                videoTimelineVo.setTimeLineSeq(String.valueOf(index + 1));

	                videoTimelineVo.setTimeLineTit(videoTimeline.getTimeline_title());
	                videoTimelineVo.setTimeLineSbTit(joinListWithNewlineLimited(videoTimeline.getTimeline_subtitle(), 166));
	                videoTimelineVo.setTimeLineSmyCtnt(videoTimeline.getTimeline_summary());
	                videoTimelineVo.setTimeLineScript(videoTimeline.getTimeline_script());

	                videoTimelineVo.setTimeLineEnglTit(videoTimeline.getKo2en_timeline_title());
	                videoTimelineVo.setTimeLineEnglSbTit(joinListWithNewline(videoTimeline.getKo2en_timeline_subtitle()));
	                videoTimelineVo.setTimeLineEnglSmyCtnt(videoTimeline.getKo2en_timeline_summary());
	                videoTimelineVo.setTimeLineEnglScript(videoTimeline.getKo2en_timeline_script());

	                String tmlnStart = videoTimeline.getTimeline_start();
	                int startSeconds = getTimeToSeconds(tmlnStart);
	                videoTimelineVo.setTimeLineStrtVu(startSeconds);

	                String tmlnEnd = videoTimeline.getTimeline_end();
	                int endSeconds = getTimeToSeconds(tmlnEnd);
	                videoTimelineVo.setTimeLineEndVu(endSeconds);

	                videoTimelineVo.setFrstRgstrId(anlsVo.getFrstRgstrId());
	                videoTimelineVo.setLastUpdusrId(anlsVo.getLastUpdusrId());

	                resultDao.insertVideoTimeline(videoTimelineVo);

	                lastTmlnEnd = endSeconds;
	            }
            }

            // 목차 영상의 타임라인 생성 정보 조회
            AnlsVo tmpAnlsVo = new AnlsVo();
            tmpAnlsVo.setCntntsId(anlsVo.getCntntsId());
            tmpAnlsVo.setSbjectId(anlsVo.getSbjectId());

            AnlsVo treeAnlsVo = resultDao.findSaveVideo(tmpAnlsVo);
            if (treeAnlsVo != null) {
                int correctTmlnEnd = lastTmlnEnd + (int)(treeAnlsVo.getScrinngTimeVu().intValue() * 0.15);

                toPrint("Compare runtime and last timeline end bound : " + treeAnlsVo.getScrinngTimeVu() + " < " + correctTmlnEnd + "(" + lastTmlnEnd + ")");
                // 600초 이하의 영상은 티임라인 비교 bypass
                if (treeAnlsVo.getScrinngTimeVu().intValue() > 600) {
                    // 재변환 시도 횟수를 초과한 경우 bypass
                    if (treeAnlsVo.getVidoAnalsNumtm() < MAX_RECONVERSION_ATTEMPTS) {
                        if (treeAnlsVo.getScrinngTimeVu().intValue() > correctTmlnEnd) {
                            return false;
                        }
                    } else {
                        toPrint("Bypass runtime and last timeline end bound check");
                    }
                } else {
                    toPrint("Bypass runtime and last timeline end bound check");
                }
            }
        }

        return true;
    }

    public void savePreview(AnlsVo videoVo) throws Exception {
        StringBuilder sb = new StringBuilder();

        String webRootPath = "";
        if (!LoadProperties.WEB_ROOT_PATH.endsWith(File.separator)) {
            webRootPath = LoadProperties.WEB_ROOT_PATH + File.separator;
        }
        sb.append(webRootPath).append(anlsVo.getSbjectId()).append(File.separator);
        sb.append(anlsVo.getCntntsId()).append(File.separator);

        String previewVideoFilePath = sb.toString();
        String previewVideoFileName = videoVo.getMediaId() + ".mp4";

        if (videoVo.getVidoFlpth() != null) {
            if (!videoVo.getVidoFlpth().endsWith(File.separator)) {
                videoVo.setVidoFlpth(videoVo.getVidoFlpth() + File.separator);
            }
        }

        File file = new File(videoVo.getVidoFlpth() + videoVo.getVidoFileNm());
        if (file.exists()) {
            File prvwFilePath = new File(previewVideoFilePath);
            if (!prvwFilePath.exists()) {
                prvwFilePath.mkdirs();
            }

            sb = new StringBuilder();
            sb.append("ffmpeg ");
            sb.append("-loglevel ").append("error ");
            sb.append("-ss ").append("00:00:00 ");
            sb.append("-t ").append("00:01:00 ");
            sb.append("-i ").append("\"").append(videoVo.getVidoFlpth()).append(videoVo.getVidoFileNm()).append("\" ");
            sb.append("-vcodec ").append("copy ");
            sb.append("-acodec ").append("copy ");
            sb.append("\"").append(previewVideoFilePath).append(previewVideoFileName).append("\" ");
            sb.append("-y ");

            String command = sb.toString();
            //toPrint("Command : " + command);

            CommandLine cmdLine = CommandLine.parse(command);

            ExecuteWatchdog watchdog = new ExecuteWatchdog(GENERATE_TIME_OUT);

            DefaultExecutor exe = new DefaultExecutor();
            exe.setWatchdog(watchdog);
            exe.execute(cmdLine);

            sb = new StringBuilder();
            sb.append(previewVideoFilePath).append(previewVideoFileName);

            String previewFile = sb.toString();

            File videoFile = new File(previewFile);
            if (videoFile.exists()) {
                VideoConVo videoConVo = new VideoConVo();
                videoConVo.setCntntsId(videoVo.getCntntsId());
                videoConVo.setPrvwVidoFlpth(previewVideoFilePath.replace(LoadProperties.WEB_ROOT_PATH, ""));
                videoConVo.setPrvwVidoFileNm(previewVideoFileName);

                resultDao.updateVideoPreview(videoConVo);

                toPrint("Preview video file(" + previewFile + ") is created.");
            } else {
                VideoConVo videoConVo = new VideoConVo();
                videoConVo.setCntntsId(videoVo.getCntntsId());

                resultDao.updateVideoPreview(videoConVo);

                toPrint("Command : " + command);
                toPrint("Preview video file(" + previewFile + ") is not created.");
            }
        } else {
            toPrint("Video file not found : " + videoVo.getVidoFlpth() + videoVo.getVidoFileNm());
        }
    }

    public void saveTimelineImage(AnlsVo videoVo, VideoTimelineVo timelineVo) throws Exception {
        StringBuilder sb = new StringBuilder();

        String webRootPath = "";
        if (!LoadProperties.WEB_ROOT_PATH.endsWith(File.separator)) {
            webRootPath = LoadProperties.WEB_ROOT_PATH + File.separator;
        }
        sb.append(webRootPath).append(anlsVo.getSbjectId()).append(File.separator);
        sb.append(anlsVo.getCntntsId()).append(File.separator);

        String imageFilePath = sb.toString();

        if (videoVo.getVidoFlpth() != null) {
            if (!videoVo.getVidoFlpth().endsWith(File.separator)) {
                videoVo.setVidoFlpth(videoVo.getVidoFlpth() + File.separator);
            }
        }

        File file = new File(videoVo.getVidoFlpth() + videoVo.getVidoFileNm());
        if (file.exists()) {
            File imgFilePath = new File(imageFilePath);
            if (!imgFilePath.exists()) {
                imgFilePath.mkdirs();
            }

            int thumnailNum = Integer.parseInt(LoadProperties.THUMNAIL_NUM);
            int interval = (timelineVo.getTimeLineEndVu() - timelineVo.getTimeLineStrtVu()) / thumnailNum;

            int intTime = 0;
            String thumnailTime = null;
            String imageFileName = null;
            for (int index = 0; index < thumnailNum; index++) {
                if (index == 0) {
                    intTime = timelineVo.getTimeLineStrtVu() + 5;
                } else {
                    intTime = timelineVo.getTimeLineStrtVu() + index * interval;
                }

                thumnailTime = getSecondsToTime(intTime);

                sb = new StringBuilder();
                sb.append(videoVo.getCntntsId()).append("_");
                sb.append(timelineVo.getTimeLineSeq()).append("_");
                sb.append(index + 1).append(".jpg");

                imageFileName = sb.toString();

                sb = new StringBuilder();
                sb.append("ffmpeg ");
                sb.append("-loglevel ").append("error ");
                sb.append("-strict ").append("unofficial ");
                sb.append("-ss ").append(thumnailTime).append(" ");
                sb.append("-i ").append("\"").append(videoVo.getVidoFlpth()).append(videoVo.getVidoFileNm()).append("\" ");
                sb.append("-f ").append("image2 ");
                sb.append("-frames:v ").append("1 ");
                sb.append("-vf ").append("scale=500:282 ");
                sb.append("-pix_fmt ").append("yuvj420p ");
                sb.append("\"").append(imageFilePath).append(imageFileName).append("\" ");
                sb.append("-y ");

                String command = sb.toString();
                //toPrint("Command : " + command);

                CommandLine cmdLine = CommandLine.parse(command);

                ExecuteWatchdog watchdog = new ExecuteWatchdog(GENERATE_TIME_OUT);

                DefaultExecutor exe = new DefaultExecutor();
                exe.setWatchdog(watchdog);
                exe.execute(cmdLine);

                sb = new StringBuilder();
                sb.append(imageFilePath).append(imageFileName);

                String imgFile = sb.toString();

                File thumbnailFile = new File(imgFile);
                if (thumbnailFile.exists()) {
                    VideoTimelineImgVo timelineImgVo = new VideoTimelineImgVo();
                    timelineImgVo.setCntntsId(timelineVo.getCntntsId());
                    timelineImgVo.setSbjectId(videoVo.getSbjectId());
                    timelineImgVo.setTimeLineSeq(timelineVo.getTimeLineSeq());
                    timelineImgVo.setImgSeq(String.valueOf(index + 1));
                    timelineImgVo.setImgFlpth(imageFilePath.replace(LoadProperties.WEB_ROOT_PATH, ""));
                    timelineImgVo.setImgflNm(imageFileName);
                    timelineImgVo.setFrstRgstrId(videoVo.getFrstRgstrId());
                    timelineImgVo.setLastUpdusrId(videoVo.getLastUpdusrId());

                    resultDao.insertVideoTimelineImg(timelineImgVo);

                    //toPrint("Thumbnail file : " + imgFile + " is created.");
                } else {
                    VideoConVo videoConVo = new VideoConVo();
                    videoConVo.setCntntsId(videoVo.getCntntsId());

                    resultDao.updateVideoPreview(videoConVo);

                    toPrint("Command : " + command);
                    toPrint("Thumbnail file : " + imgFile + " is not created.");
                }
            }

            toPrint("Timeline thumbnail file is created.");
        } else {
            toPrint("Video file not found : " + videoVo.getVidoFlpth() + videoVo.getVidoFileNm());
        }
    }

    public int getTimeToSeconds(String time) {
        if (time == null) {
            return 0;
        }

        String[] timeParts = time.split(":");
        if (timeParts != null && timeParts.length == 3) {
            // 시, 분, 초를 각각 추출하여 정수로 변환
            int hours = Integer.parseInt(timeParts[0]);
            int minutes = Integer.parseInt(timeParts[1]);

            String secondsPart = timeParts[2]; // 예: "45" 또는 "45,123"
            int seconds = 0;
            int milliseconds = 0;

            // 쉼표(,)를 포함하고 있는지 확인
            if (secondsPart.contains(",")) {
                // 쉼표를 기준으로 문자열을 분리
                String[] parts = secondsPart.split(",");
                seconds = Integer.parseInt(parts[0]);      // 쉼표 앞부분은 초(seconds)
                milliseconds = Integer.parseInt(parts[1]); // 쉼표 뒷부분은 밀리초(milliseconds)
            } else {
                // 쉼표가 없으면 전체를 초(seconds)로 간주
                seconds = Integer.parseInt(secondsPart);
            }

            // 시, 분, 초를 초로 변환
            int totalSeconds = (hours * 3600) + (minutes * 60) + seconds;

            return totalSeconds;
        } else {
            return 0;
        }
    }

    public String getSecondsToTime(int totalSeconds) {
        int hours = totalSeconds / 3600;
        int minutes = (totalSeconds % 3600) / 60;
        int seconds = totalSeconds % 60;

        // 결과를 00:00:00 형식으로 출력 (두 자리 수로 맞추기)
        return String.format("%02d:%02d:%02d", hours, minutes, seconds);
    }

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

    private String joinListWithNewline(List<String> contents) {
        if (contents == null || contents.isEmpty()) {
            return "";
        }
        return String.join("\n", contents).trim();
    }

    private String joinListWithNewlineLimited(List<String> contents, int maxLength) {
        if (contents == null || contents.isEmpty()) return "";

        StringBuilder sb = new StringBuilder();
        for (String line : contents) {
            if (sb.length() + line.length() + 1 > maxLength) { // +1은 줄바꿈 문자 고려
                break;
            }
            if (sb.length() > 0) {
                sb.append("\n");
            }
            sb.append(line);
        }
        return sb.toString();
    }
}