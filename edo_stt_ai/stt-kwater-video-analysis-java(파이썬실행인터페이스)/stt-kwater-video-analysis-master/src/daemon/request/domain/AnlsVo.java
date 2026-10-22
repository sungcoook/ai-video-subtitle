package daemon.request.domain;

import java.util.Date;

import daemon.com.dao.BaseVo;
import lombok.Getter;
import lombok.Setter;
import lombok.ToString;

@Getter
@Setter
@ToString
public class AnlsVo extends BaseVo {

    // 영상분석순번
    private Long vidoAnalsSeq;

    // 과목ID
    private String sbjectId;

    // 과목명
    private String sbjectNm;

    // 컨텐츠ID
    private String cntntsId;

    // 컨텐츠명
    private String cntntsNm;

    // 상영시간값
    private Integer scrinngTimeVu;

    // 영상파일경로
    private String vidoFlpth;

    // 영상파일명
    private String vidoFileNm;

    // 영상분석상태코드
    private String vidoAnalsStatCd;

    // 영상분석종류코드
    private String vidoAnalsKndCd;

    // 영상분석오류내용
    private String vidoAnalsErrCtnt;

    // 영상분석횟수
    private Integer vidoAnalsNumtm;

    // 매체ID
    private String mediaId;

    // 컨텐츠한글자막내용
    private String cntntsKoreanCaptCtnt;

    // 컨텐츠JSON내용
    private String cntntsJsonCtnt;

    // 영상분석시작일시
    private Date vidoAnalsStrtDt;

    // 영상분석종료일시
    private Date vidoAnalsEndDt;

}