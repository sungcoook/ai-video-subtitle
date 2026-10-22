package daemon.result.domain;

import daemon.com.dao.BaseVo;
import lombok.Getter;
import lombok.Setter;
import lombok.ToString;

@Getter
@Setter
@ToString
public class VideoTimelineVo extends BaseVo {

    /* 목차코드 */
    private String cntntsId;

    /* 과목ID */
    private String sbjectId;

    /* 타임라인순번 */
    private String timeLineSeq;

    /* 타임라인제목 */
    private String timeLineTit;

    /* 타임라인부제목 */
    private String timeLineSbTit;

    /* 타임라인내용요약 */
    private String timeLineSmyCtnt;

    /* 타임라인스크립트 */
    private String timeLineScript;

    /* 타임라인영어제목 */
    private String timeLineEnglTit;

    /* 타임라인영어부제목 */
    private String timeLineEnglSbTit;

    /* 타임라인영어내용요약 */
    private String timeLineEnglSmyCtnt;

    /* 타임라인영어스크립트 */
    private String timeLineEnglScript;

    /* 타임라인시작 */
    private int timeLineStrtVu;

    /* 타임라인종료 */
    private int timeLineEndVu;

}