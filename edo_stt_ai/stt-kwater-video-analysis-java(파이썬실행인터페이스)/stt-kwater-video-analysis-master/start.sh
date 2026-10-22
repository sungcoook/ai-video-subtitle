#! /bin/bash
###########################################################################################################
# ENV
###########################################################################################################
JAVA_HOME=/usr/lib/jvm/java-1.8.0-openjdk
PROCESS_ID=mecVideoAnls
BASE_PATH="/home/tec/mecVideoAnls"

###########################################################################################################
# CLASS_PATH
###########################################################################################################
CLASS_PATH="."
CLASS_PATH="${CLASS_PATH}:${BASE_PATH}/config"
CLASS_PATH="${CLASS_PATH}:${BASE_PATH}/classes"
CLASS_PATH="${CLASS_PATH}:${BASE_PATH}/lib/commons-exec-1.3.jar"
CLASS_PATH="${CLASS_PATH}:${BASE_PATH}/lib/commons-io-2.11.0.jar"
CLASS_PATH="${CLASS_PATH}:${BASE_PATH}/lib/commons-lang3-3.12.0.jar"
CLASS_PATH="${CLASS_PATH}:${BASE_PATH}/lib/ibatis-sqlmap-2.3.4.726.jar"
CLASS_PATH="${CLASS_PATH}:${BASE_PATH}/lib/jackson-annotations-2.13.5.jar"
CLASS_PATH="${CLASS_PATH}:${BASE_PATH}/lib/jackson-core-2.13.5.jar"
CLASS_PATH="${CLASS_PATH}:${BASE_PATH}/lib/jackson-databind-2.13.5.jar"
CLASS_PATH="${CLASS_PATH}:${BASE_PATH}/lib/javax.servlet-api-4.0.1.jar"
CLASS_PATH="${CLASS_PATH}:${BASE_PATH}/lib/jsoup-1.18.1.jar"
CLASS_PATH="${CLASS_PATH}:${BASE_PATH}/lib/log4jdbc-log4j2-jdbc4.1-1.16.jar"
CLASS_PATH="${CLASS_PATH}:${BASE_PATH}/lib/logback-classic-1.3.14.jar"
CLASS_PATH="${CLASS_PATH}:${BASE_PATH}/lib/logback-core-1.3.14.jar"
CLASS_PATH="${CLASS_PATH}:${BASE_PATH}/lib/lombok.jar"
CLASS_PATH="${CLASS_PATH}:${BASE_PATH}/lib/mybatis-3.5.16.jar"
CLASS_PATH="${CLASS_PATH}:${BASE_PATH}/lib/slf4j-api-2.0.7.jar"

###########################################################################################################
# CLASS_PATH - JDBC
###########################################################################################################
CLASS_PATH="${CLASS_PATH}:${BASE_PATH}/lib/mysql-connector-java-5.1.49.jar"

###########################################################################################################
# START
###########################################################################################################
cd ${BASE_PATH}

RUN_PID=`ps -ef | grep "mec.pid=${PROCESS_ID}" | grep -v "grep" | awk '{print $2}'`

if [ $RUN_PID > 0 ]
then
echo ${PROCESS_ID}' is already running ... '
else
nohup ${JAVA_HOME}/bin/java -Dmec.pid=${PROCESS_ID} -cp ${CLASS_PATH} -server -Xms64m -Xmx3072m daemon.EduVideoMain >> ${BASE_PATH}/nohup.out &
fi

sleep 1

cd ${BASE_PATH}