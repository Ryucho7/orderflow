package io.github.ryucho7.store;

import jakarta.servlet.http.HttpServletRequest;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.URI;
import java.util.Set;
import org.apache.catalina.connector.Connector;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.web.embedded.tomcat.TomcatServletWebServerFactory;
import org.springframework.boot.web.server.WebServerFactoryCustomizer;
import org.springframework.stereotype.Component;

/** 휴대폰 체험을 켰을 때만 직원용 포트와 별개인 손님 전용 커넥터를 연다. */
@Component
public class PhonePort implements WebServerFactoryCustomizer<TomcatServletWebServerFactory> {
    static final int PORT=4190;
    private static final Set<String> ASSETS=Set.of("/guest.js","/shops.js","/cafe.css","/street.css",
        "/PretendardVariable.woff2","/favicon.ico");
    private final String origin;
    public PhonePort(@Value("${street.phone:}") String origin) throws java.net.UnknownHostException {
        this.origin=origin;
        if(origin.isEmpty())return;
        var uri=URI.create(origin);
        if(uri.getHost()==null||!uri.getHost().matches("[0-9]+([.][0-9]+){3}")||
            !origin.equals("http://"+uri.getHost()+":"+uri.getPort())||uri.getPort()<1024||uri.getPort()>65535)
            throw new IllegalArgumentException("손님 주소 형식 오류");
        var address=InetAddress.getByName(uri.getHost());
        if(!(address instanceof Inet4Address)||!address.isSiteLocalAddress())
            throw new IllegalArgumentException("손님 전용 사설 주소 필요");
    }

    /** 사설망 모드에서만 지정한 IP에 게시한다. */
    @Override public void customize(TomcatServletWebServerFactory factory){
        if(origin.isEmpty())return;
        Connector guest=new Connector(TomcatServletWebServerFactory.DEFAULT_PROTOCOL);
        guest.setPort(PORT);
        guest.setProperty("maxConnections","64");
        guest.setProperty("maxThreads","12");
        guest.setProperty("connectionTimeout","10000");
        factory.addAdditionalTomcatConnectors(guest);
    }

    String linkOrigin(String local){return origin.isEmpty()?local:origin;}
    /** Host 헤더가 조작돼도 실제 수신 포트를 기준으로 손님에게는 정해진 경로만 허용한다. */
    boolean allows(HttpServletRequest req,String local){
        boolean phone=req.getLocalPort()==PORT;
        String expected=phone?origin:local;
        if(expected.isEmpty()||!expected.equals("http://"+req.getHeader("Host")))return false;
        boolean read=Set.of("GET","HEAD").contains(req.getMethod());
        if(!read&&(!"POST".equals(req.getMethod())||!expected.equals(req.getHeader("Origin"))))return false;
        if(!phone)return true;
        String path=req.getRequestURI();
        if(read)return ASSETS.contains(path)||path.matches("/q/[a-f0-9]{48}(/catalog)?");
        // 휴대폰 주문과 상태 확인은 여섯 수량 칸과 요청 번호만 사용한다.
        return path.matches("/q/[a-f0-9]{48}")&&req.getContentLengthLong()>0&&req.getContentLengthLong()<=2048;
    }
}
