package daemon.request.domain;

import daemon.com.dao.BaseVo;
import lombok.Getter;
import lombok.Setter;
import lombok.ToString;

@Getter
@Setter
@ToString
public class AnlsLogVo extends BaseVo {

	// 로그 순번
	private Long logSeq;

	// 영상 분석 순번
	private Long vidoAnalsSeq;

	// 영상 분석 로그 ID
	private String vidoAnalsLogId;

	// 로그 내용
	private String logCtnt;

}